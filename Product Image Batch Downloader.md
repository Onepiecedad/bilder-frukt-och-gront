# Product Image Batch Downloader

This is a Streamlit application designed to automate the process of finding, selecting, and downloading product images in bulk. It supports single-product searches and batch processing from an Excel or CSV file.

## Features
- **Configurable Image Sources:** Supports Google Custom Search Engine (CSE), Unsplash, and Pexels.
- **Intelligent Selection:** Uses a scoring algorithm based on title match, resolution, and source quality to select the best image.
- **Batch Processing:** Reads product names from a specified column in an uploaded Excel/CSV file.
- **Image Processing:** Resizes images to a maximum width/height and converts to the desired format (JPG/PNG).
- **Logging:** Generates an exportable Excel log file with the status, URL, score, and file path for every product processed.

## Setup and Installation

### 1. Prerequisites
You need **Python 3.8+** installed on your system.

### 2. Install Dependencies
Open your terminal or command prompt, navigate to the project directory, and run:

```bash
pip install -r requirements.txt
```

### 3. Configure API Keys
The application requires API keys for the image search providers.

1.  **Rename** the provided `.env.example` file to simply `.env`.
2.  **Edit** the `.env` file and fill in the required API keys for the services you plan to use.

**Example `.env` structure:**
```ini
# Google Custom Search Engine (CSE) API
GOOGLE_API_KEY=YOUR_GOOGLE_API_KEY
GOOGLE_CSE_ID=YOUR_GOOGLE_CSE_ID

# Unsplash API
UNSPLASH_ACCESS_KEY=YOUR_UNSPLASH_ACCESS_KEY

# Pexels API
PEXELS_API_KEY=YOUR_PEXELS_API_KEY
```

### 4. Run the Application
Start the Streamlit application from your terminal:

```bash
streamlit run app.py
```

This will open the application in your web browser.

## Usage
1.  **Configure Settings:** Use the **Sidebar** to set your preferred image source, output folder, image size limits, and safety keywords.
2.  **Single Search:** Use **Card 1** to quickly search and save an image for a single product name.
3.  **Batch Mode:** Use **Card 2** to upload your Excel/CSV file, select the column with product names, and click "Run Batch".
4.  **Review Results:** The **Batch Results** section will display the log table, which you can export as an Excel file.

All downloaded images will be saved in a timestamped subfolder inside the specified output folder (e.g., `downloaded_images/YYYYMMDD_HHMM/`).
