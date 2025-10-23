import streamlit as st
import pandas as pd
import requests
import os
import re
import time
import uuid
from io import BytesIO
from datetime import datetime
from PIL import Image
from dotenv import load_dotenv
from typing import List, Dict, Any, Optional
from abc import ABC, abstractmethod
from urllib.parse import urlparse, parse_qs
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tqdm import tqdm

# --- Configuration and Setup ---

# Load environment variables from .env file
load_dotenv()

# Set Streamlit page configuration
st.set_page_config(
    page_title="Product Image Batch Downloader",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- Data Structures ---

class ImageCandidate:
    """A data structure to hold information about a potential image match."""
    def __init__(self, url: str, source: str, width: int, height: int, title: str, metadata: Dict[str, Any] = None):
        self.url = url
        self.source = source
        self.width = width
        self.height = height
        self.title = title
        self.metadata = metadata if metadata is not None else {}
        self.score = 0

    def __repr__(self):
        return f"ImageCandidate(source={self.source}, score={self.score}, url={self.url[:50]}...)"

# --- Helper Functions ---

def slugify(text: str) -> str:
    """Converts text to a URL-friendly slug."""
    text = re.sub(r'[^\w\s-]', '', text).strip().lower()
    text = re.sub(r'[-\s]+', '_', text)
    return text

def normalize_product_name(name: str) -> str:
    """Removes common weight/unit indicators for better search queries."""
    # Regex to remove common patterns like 150g, 1kg, 2-pack, 500ml, etc.
    name = re.sub(r'\s\d+([gmk]g|ml|cl|l|pack|pcs|st|stk|st)\b', '', name, flags=re.IGNORECASE).strip()
    return name.lower()

def build_search_queries(product_name: str) -> List[str]:
    """
    Builds a list of search query variants based on the product name.
    
    The original requirement was to handle a Swedish example ("rädisor" -> "radishes"), 
    but without a full translation dictionary, we'll focus on structural variants.
    A full implementation would require a translation/synonym service.
    """
    normalized_name = normalize_product_name(product_name)
    
    # 1. Base query (original name)
    queries = [product_name]
    
    # 2. Normalized query
    if normalized_name not in queries:
        queries.append(normalized_name)
        
    # 3. Simple word permutations (up to 3 words)
    words = normalized_name.split()
    if len(words) > 1:
        # Example: "bag of radishes" -> "radishes bag"
        if len(words) <= 3:
            queries.append(" ".join(words[::-1]))
        
        # Example: "bag of radishes" -> "radishes"
        if len(words) >= 3 and words[1] == "of":
            queries.append(" ".join(words[2:]))
        
    # Ensure uniqueness and return top 3
    return list(dict.fromkeys(queries))[:3]

def score_candidate(product_name: str, candidate: ImageCandidate, exclude_keywords: List[str]) -> int:
    """
    Scores an image candidate based on the defined acceptance criteria.
    Score is 0-100.
    """
    score = 0
    product_name_lower = product_name.lower()
    
    # 1. Title/Alt/Tags match (max +40)
    title_lower = candidate.title.lower()
    
    # Exact match (e.g., product name is a substring of the title)
    if product_name_lower in title_lower:
        score += 40
    # Partial match (e.g., most words from the product name are in the title)
    elif all(word in title_lower for word in product_name_lower.split() if len(word) > 2):
        score += 20
        
    # 2. Object type/Context match (max +10) - Simplified logic
    if "bag" in product_name_lower and ("bag" in title_lower or "package" in title_lower):
        score += 10
    
    # 3. NSFW/watermark/suspicious check (score = 0)
    # This is highly dependent on API metadata, which is often unavailable.
    # We'll use a simplified check for common "bad" keywords in the title/URL.
    suspicious_keywords = ["watermark", "logo", "clipart", "cartoon", "nsfw", "sex", "porn", "free stock"]
    if any(k in title_lower or k in candidate.url for k in suspicious_keywords):
        return 0
    
    # 4. Exclude keywords from settings
    if any(k.lower() in title_lower for k in exclude_keywords):
        return 0
    
    # 5. Resolution (max +10)
    shortest_side = min(candidate.width, candidate.height)
    if shortest_side >= 1000:
        score += 10
    elif shortest_side >= 500:
        score += 5
        
    # 6. Source quality priority (max +10) - Arbitrary assignment
    source_priority = {
        "Google CSE": 10,
        "Unsplash": 8,
        "Pexels": 7,
        "Web Scraper": 5
    }
    score += source_priority.get(candidate.source, 0)
    
    # Set the final score on the candidate object
    candidate.score = score
    return score

def select_best_image(product_name: str, candidates: List[ImageCandidate], exclude_keywords: List[str]) -> Optional[ImageCandidate]:
    """Applies the scoring algorithm and selects the best candidate."""
    if not candidates:
        return None
        
    for candidate in candidates:
        score_candidate(product_name, candidate, exclude_keywords)
        
    # Sort by score (descending), then by shortest side (descending for tie-breaker)
    candidates.sort(key=lambda c: (c.score, min(c.width, c.height)), reverse=True)
    
    # Return the best candidate if its score is above a minimum threshold (e.g., 20)
    if candidates[0].score > 20:
        return candidates[0]
    
    return None

def download_and_save_image(url: str, output_path: str, max_width: int, max_height: int, image_format: str) -> str:
    """Downloads, resizes, and saves the image."""
    try:
        response = requests.get(url, stream=True, timeout=10)
        response.raise_for_status()

        # Kontrollera att svaret är en bild
        content_type = response.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            return f"Error: URL does not point to a valid image (Content-Type: {content_type})"

        try:
            image = Image.open(BytesIO(response.content))
        except Exception as e:
            return f"Error: Could not open image file. {e}"

        original_format = image.format

        # Resize if necessary
        if image.width > max_width or image.height > max_height:
            image.thumbnail((max_width, max_height))

        # Determine final path and format
        final_format = image_format.upper()
        if final_format == "JPG":
            image = image.convert("RGB") # Ensure JPG is RGB
            image.save(output_path, "JPEG", quality=90)
        elif final_format == "PNG":
            image.save(output_path, "PNG")
        else:
            # Default to original format if requested format is unknown
            image.save(output_path)
            
        return output_path
        
    except requests.exceptions.RequestException as e:
        return f"Download Error: {e}"
    except Exception as e:
        return f"Processing Error: {e}"

# --- Image Provider Classes (Strategy Pattern) ---

class ImageProvider(ABC):
    """Abstract base class for all image search providers."""
    
    def __init__(self, api_key: str, max_results: int):
        self.api_key = api_key
        self.max_results = max_results
        self.source_name = self.__class__.__name__.replace("Provider", "")
        
    @abstractmethod
    def search(self, query: str) -> List[ImageCandidate]:
        """Performs the search and returns a list of ImageCandidate objects."""
        pass

class GoogleCSEProvider(ImageProvider):
    """Google Custom Search Engine Image Provider."""
    
    def __init__(self, api_key: str, cse_id: str, max_results: int):
        super().__init__(api_key, max_results)
        self.cse_id = cse_id
        self.service = build("customsearch", "v1", developerKey=self.api_key)

    def search(self, query: str) -> List[ImageCandidate]:
        candidates = []
        try:
            # Google CSE API has a max of 10 results per page.
            res_count = min(self.max_results, 10)
            
            result = self.service.cse().list(
                q=query,
                cx=self.cse_id,
                searchType='image',
                num=res_count,
                safe='high' # High level of filtering for adult content
            ).execute()
            
            if 'items' in result:
                for item in result['items']:
                    # Extract image metadata from image object if available
                    image_meta = item.get('image', {})
                    candidates.append(ImageCandidate(
                        url=item['link'],
                        source=self.source_name,
                        width=image_meta.get('width', 0),
                        height=image_meta.get('height', 0),
                        title=item.get('title', query),
                        metadata=item
                    ))
        except HttpError as e:
            st.error(f"Google CSE Error for query '{query}': {e}")
        except Exception as e:
            st.error(f"An unexpected error occurred in Google CSE: {e}")
            
        return candidates

class UnsplashProvider(ImageProvider):
    """Unsplash Image Provider (using direct API calls)."""
    
    def __init__(self, api_key: str, max_results: int):
        super().__init__(api_key, max_results)
        self.base_url = "https://api.unsplash.com/search/photos"

    def search(self, query: str) -> List[ImageCandidate]:
        candidates = []
        try:
            params = {
                "query": query,
                "per_page": min(self.max_results, 30), # Unsplash max is 30 per page
                "client_id": self.api_key,
                "orientation": "landscape"
            }
            response = requests.get(self.base_url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            for item in data.get('results', []):
                # Unsplash provides multiple sizes, we'll use the 'regular' link for download
                candidates.append(ImageCandidate(
                    url=item['urls']['regular'],
                    source=self.source_name,
                    width=item.get('width', 0),
                    height=item.get('height', 0),
                    title=item.get('description') or item.get('alt_description') or query,
                    metadata=item
                ))
        except requests.exceptions.RequestException as e:
            st.error(f"Unsplash API Error for query '{query}': {e}")
        except Exception as e:
            st.error(f"An unexpected error occurred in Unsplash: {e}")
            
        return candidates

class PexelsProvider(ImageProvider):
    """Pexels Image Provider."""
    
    def __init__(self, api_key: str, max_results: int):
        super().__init__(api_key, max_results)
        self.base_url = "https://api.pexels.com/v1/search"

    def search(self, query: str) -> List[ImageCandidate]:
        candidates = []
        try:
            headers = {"Authorization": self.api_key}
            params = {
                "query": query,
                "per_page": min(self.max_results, 80), # Pexels max is 80 per page
                "orientation": "landscape"
            }
            response = requests.get(self.base_url, headers=headers, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            for item in data.get('photos', []):
                # Pexels provides multiple sizes, we'll use the 'large' link for download
                candidates.append(ImageCandidate(
                    url=item['src']['large'],
                    source=self.source_name,
                    width=item.get('width', 0),
                    height=item.get('height', 0),
                    title=item.get('alt', query),
                    metadata=item
                ))
        except requests.exceptions.RequestException as e:
            st.error(f"Pexels API Error for query '{query}': {e}")
        except Exception as e:
            st.error(f"An unexpected error occurred in Pexels: {e}")
            
        return candidates

# --- Main Application Logic ---

def get_provider(provider_name: str, max_results: int) -> Optional[ImageProvider]:
    """Factory function to get the selected ImageProvider instance."""
    if provider_name == "Google CSE":
        api_key = os.getenv("GOOGLE_API_KEY")
        cse_id = os.getenv("GOOGLE_CSE_ID")
        if api_key and cse_id:
            return GoogleCSEProvider(api_key, cse_id, max_results)
        else:
            st.warning("Google CSE API keys not found in .env. Please check GOOGLE_API_KEY and GOOGLE_CSE_ID.")
    elif provider_name == "Unsplash":
        api_key = os.getenv("UNSPLASH_ACCESS_KEY")
        if api_key:
            return UnsplashProvider(api_key, max_results)
        else:
            st.warning("Unsplash API key not found in .env. Please check UNSPLASH_ACCESS_KEY.")
    elif provider_name == "Pexels":
        api_key = os.getenv("PEXELS_API_KEY")
        if api_key:
            return PexelsProvider(api_key, max_results)
        else:
            st.warning("Pexels API key not found in .env. Please check PEXELS_API_KEY.")
    elif provider_name == "Bing Image Search":
        # Bing is not implemented due to complexity of scraping or need for Azure subscription.
        # For a full implementation, a BingSearchProvider class would be added here.
        st.error("Bing Image Search is not implemented in this version. Please choose another provider.")
        return None
        
    return None

def process_product(product_name: str, provider: ImageProvider, settings: Dict[str, Any], index: int = 0) -> Dict[str, Any]:
    """
    Core logic to search, score, select, and download an image for a single product.
    Returns a dictionary of result data for the log.
    """
    result = {
        "ProductName": product_name,
        "ImageFile": "",
        "Source": provider.source_name,
        "URL": "",
        "Score": 0,
        "Status": "Failed",
        "Notes": "No image found."
    }
    
    all_candidates: List[ImageCandidate] = []
    
    # 1. Build search queries
    queries = build_search_queries(product_name)
    
    # 2. Search with all query variants
    for query in queries:
        new_candidates = provider.search(query)
        all_candidates.extend(new_candidates)
        # Apply rate-limit delay
        time.sleep(settings["rate_limit_delay"])
        
    # 3. Select the best image
    best_candidate = select_best_image(product_name, all_candidates, settings["exclude_keywords"])
    
    if best_candidate:
        # 4. Save image locally
        output_dir = settings["output_folder"]
        os.makedirs(output_dir, exist_ok=True)

        # Default filename: {$index_padded}_{slug(productname)}.jpg
        padded_index = str(index).zfill(4)
        filename = f"{padded_index}_{slugify(product_name)}.{settings['image_format'].lower()}"
        output_path = os.path.join(output_dir, filename)
        
        download_result = download_and_save_image(
            best_candidate.url, 
            output_path, 
            settings["max_width"], 
            settings["max_height"], 
            settings["image_format"]
        )
        
        if download_result.startswith("Download Error") or download_result.startswith("Processing Error"):
            result["Notes"] = download_result
        else:
            # Success
            result["ImageFile"] = output_path
            result["URL"] = best_candidate.url
            result["Score"] = best_candidate.score
            result["Status"] = "Success"
            result["Notes"] = ""
    
    return result

def run_batch_mode(df: pd.DataFrame, column_name: str, provider: ImageProvider, settings: Dict[str, Any]):
    """Handles the batch processing of products from a DataFrame."""
    if column_name not in df.columns:
        st.error(f"The selected column '{column_name}' was not found in the uploaded file.")
        return
        
    products = df[column_name].dropna().astype(str).tolist()
    total_products = len(products)
    
    if total_products == 0:
        st.warning("No product names found in the selected column.")
        return
        
    st.info(f"Starting batch process for {total_products} products...")
    
    results_list = []
    progress_bar = st.progress(0)
    status_text = st.empty()
    
    for i, product_name in enumerate(products, 1):
        status_text.text(f"Processing product {i}/{total_products}: {product_name}")
        
        # Process the product
        result = process_product(product_name, provider, settings, i)
        results_list.append(result)
        
        # Update progress bar
        progress_bar.progress(i / total_products)
        
    status_text.success("Batch processing complete!")
    
    # Combine results with original DataFrame (optional, but useful for full log)
    results_df = pd.DataFrame(results_list)
    
    # Merge with original data to retain all columns
    # We use a unique ID to merge if the original DF has duplicates, but for simplicity,
    # we'll assume the order is preserved and just concatenate.
    final_log_df = results_df
    
    st.session_state.batch_results = final_log_df
    st.session_state.batch_run = True

# --- Streamlit UI Components ---

def get_settings() -> Dict[str, Any]:
    """Collects and returns all settings from the sidebar."""
    return {
        "image_source": st.session_state.image_source,
        "output_folder": st.session_state.output_folder,
        "max_width": st.session_state.max_width,
        "max_height": st.session_state.max_height,
        "image_format": st.session_state.image_format,
        "filename_pattern": st.session_state.filename_pattern, # Not fully used, but stored
        "max_search_results": st.session_state.max_search_results,
        "timeout": st.session_state.timeout, # Not fully used, but stored
        "rate_limit_delay": st.session_state.rate_limit_delay,
        "exclude_keywords": [k.strip() for k in st.session_state.exclude_keywords.split(',') if k.strip()]
    }

def sidebar_settings():
    """Renders all configuration settings in the sidebar."""
    st.sidebar.title("⚙️ Settings")
    
    # Use st.session_state to persist values across runs
    if 'output_folder' not in st.session_state:
        st.session_state.output_folder = "downloaded_images"
    if 'image_source' not in st.session_state:
        st.session_state.image_source = "Google CSE"
    if 'max_width' not in st.session_state:
        st.session_state.max_width = 1000
    if 'max_height' not in st.session_state:
        st.session_state.max_height = 1000
    if 'image_format' not in st.session_state:
        st.session_state.image_format = "JPG"
    if 'filename_pattern' not in st.session_state:
        st.session_state.filename_pattern = "{$index_padded}_{slug(productname)}.{format}"
    if 'max_search_results' not in st.session_state:
        st.session_state.max_search_results = 5
    if 'timeout' not in st.session_state:
        st.session_state.timeout = 10
    if 'rate_limit_delay' not in st.session_state:
        st.session_state.rate_limit_delay = 1
    if 'exclude_keywords' not in st.session_state:
        st.session_state.exclude_keywords = "clipart, cartoon, logo, free stock"
        
    st.sidebar.subheader("Image Source API")
    st.sidebar.selectbox(
        "Choose image source/API",
        ["Google CSE", "Unsplash", "Pexels", "Bing Image Search"],
        key='image_source'
    )
    st.sidebar.caption("API keys must be configured in the `.env` file.")
    
    st.sidebar.subheader("Output & File Settings")
    st.sidebar.text_input("Output Folder", key='output_folder')
    
    col1, col2 = st.sidebar.columns(2)
    col1.number_input("Max Width (px)", min_value=100, max_value=4000, value=1000, step=100, key='max_width')
    col2.number_input("Max Height (px)", min_value=100, max_value=4000, value=1000, step=100, key='max_height')
    
    st.sidebar.selectbox("Image Format", ["JPG", "PNG"], key='image_format')
    st.sidebar.text_input("Filename Pattern", key='filename_pattern', disabled=True)
    st.sidebar.caption("Pattern: `{$index_padded}_{slug(productname)}.{format}`")
    
    st.sidebar.subheader("Search & Safety Settings")
    st.sidebar.number_input(
        "Max search results per product", 
        min_value=1, max_value=50, value=5, step=1, key='max_search_results'
    )
    st.sidebar.number_input(
        "Rate-limit delay (seconds)",
        min_value=0.1, max_value=10.0, value=1.0, step=0.1, key='rate_limit_delay'
    )
    st.sidebar.text_input(
        "Exclude keywords (comma-separated)",
        key='exclude_keywords'
    )

def single_search_card():
    """Renders the single product search interface."""
    st.header("Card 1: Single Product Search")
    
    with st.form("single_search_form"):
        product_name = st.text_input("Product Name (e.g., bag of radishes 150g)", key='single_product_name')
        submitted = st.form_submit_button("Search & Save Image")
        
        if submitted and product_name:
            settings = get_settings()
            provider = get_provider(settings["image_source"], settings["max_search_results"])
            
            if provider:
                with st.spinner(f"Searching for '{product_name}' via {provider.source_name}..."):
                    result = process_product(product_name, provider, settings, 1)
                    
                    if result["Status"] == "Success":
                        st.success(f"Image successfully saved!")
                        # Visa bildförhandsvisning
                        try:
                            st.image(result["ImageFile"], caption="Preview", use_column_width=True)
                        except Exception as e:
                            st.warning(f"Kunde inte visa bildförhandsvisning: {e}")
                        # Visa logginfo
                        st.json({
                            "File": result["ImageFile"],
                            "URL": result["URL"],
                            "Score": result["Score"],
                            "Notes": result["Notes"]
                        })
                        # Extra loggning
                        st.write(f"Bild sparad till: {result['ImageFile']}")
                    else:
                        st.error(f"Search failed: {result['Notes']}")
            else:
                st.error("Please configure a valid Image Source API in the sidebar.")

def batch_mode_card():
    """Renders the batch mode interface."""
    st.header("Card 2: Batch Mode")
    
    uploaded_file = st.file_uploader("Upload Excel/CSV file", type=["xlsx", "csv"])
    
    if uploaded_file:
        try:
            if uploaded_file.name.endswith('.csv'):
                df = pd.read_csv(uploaded_file)
            else:
                df = pd.read_excel(uploaded_file)
                
            st.dataframe(df.head())
            
            column_name = st.selectbox(
                "Select the column containing product names",
                df.columns,
                key='batch_column_name'
            )
            
            if st.button("Run Batch"):
                settings = get_settings()
                provider = get_provider(settings["image_source"], settings["max_search_results"])
                
                if provider:
                    run_batch_mode(df, column_name, provider, settings)
                else:
                    st.error("Please configure a valid Image Source API in the sidebar.")
                    
        except Exception as e:
            st.error(f"Error reading file: {e}")

def results_table():
    """Renders the results table and export button."""
    st.header("Batch Results")
    
    if 'batch_run' in st.session_state and st.session_state.batch_run:
        results_df = st.session_state.batch_results
        st.dataframe(results_df)
        
        # Export button for Excel log
        @st.cache_data
        def convert_df_to_excel(df):
            output = BytesIO()
            with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
                df.to_excel(writer, index=False, sheet_name='Image_Log')
            processed_data = output.getvalue()
            return processed_data

        excel_data = convert_df_to_excel(results_df)
        
        st.download_button(
            label="Export Log to Excel",
            data=excel_data,
            file_name=f"image_download_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        st.info("Run a batch process to see results here.")

# --- Main App Execution ---

def main():
    """The main function to run the Streamlit application."""
    st.title("📦 Product Image Batch Downloader")
    st.markdown("---")
    
    # Initialize session state for results
    if 'batch_results' not in st.session_state:
        st.session_state.batch_results = pd.DataFrame()
    if 'batch_run' not in st.session_state:
        st.session_state.batch_run = False
        
    sidebar_settings()
    
    col_single, col_batch = st.columns(2)
    
    with col_single:
        single_search_card()
        
    with col_batch:
        batch_mode_card()
        
    st.markdown("---")
    results_table()

if __name__ == "__main__":
    main()

