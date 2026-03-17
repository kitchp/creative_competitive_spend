#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Downloader - Handles media downloads using requests
This module does NOT import Streamlit.
"""

import html
import logging
import requests
from pathlib import Path
from typing import Optional
from core.browser_worker import BrowserAuth

logger = logging.getLogger(__name__)


def normalise_url(url: str) -> str:
    """
    Normalize URL by converting HTML entities back to characters.
    Fixes &amp; -> & issue that causes 400 errors.
    """
    if not url:
        return url
    normalized = html.unescape(url)
    return normalized


def download_media_from_url(
    media_url: str,
    filename: str,
    auth: Optional[BrowserAuth] = None,
    temp_media_dir: str = "temporary_media"
) -> Optional[str]:
    """
    Download media from URL using requests.
    
    Args:
        media_url: URL to download from
        filename: Local filename to save to
        auth: BrowserAuth with cookies/headers (optional)
        temp_media_dir: Directory to save files
        
    Returns:
        Path to downloaded file, or None if failed
    """
    try:
        normalized_url = normalise_url(media_url)
        logger.info(f"Downloading media from: {normalized_url}")

        session = requests.Session()
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
        }
        
        if auth and auth.headers:
            headers.update(auth.headers)

        session.headers.update(headers)

        if auth and auth.cookies:
            session.cookies.update(auth.cookies)

        if 'localhost' in normalized_url.lower():
            logger.warning(f"Skipping invalid URL with localhost: {normalized_url}")
            return None

        response = session.get(normalized_url, stream=True, timeout=30, allow_redirects=True)
        
        # Check if we got redirected to login page
        if 'login' in response.url.lower() or 'vivvix.com/login' in response.url:
            logger.warning(f"URL redirected to login page: {normalized_url} -> {response.url}")
            # Try to get cookies from browser session and retry
            if auth and auth.cookies:
                logger.debug("Retrying with fresh cookies...")
                session.cookies.clear()
                session.cookies.update(auth.cookies)
                response = session.get(normalized_url, stream=True, timeout=30, allow_redirects=True)
                if 'login' in response.url.lower():
                    logger.error(f"Still redirected to login after cookie refresh: {normalized_url}")
                    return None
        
        response.raise_for_status()

        temp_dir = Path(temp_media_dir)
        temp_dir.mkdir(exist_ok=True)
        
        filepath = temp_dir / filename
        
        with open(filepath, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        
        logger.info(f"Successfully downloaded: {filename}")
        return str(filepath)
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to download media from {media_url}: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error downloading {media_url}: {e}")
        return None


