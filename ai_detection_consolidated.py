#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Meta Competitive Spend Categorisation 2.0 - Consolidated AI Detection Pipeline
Complete self-contained solution for detecting AI-related content in competitive advertising creatives
"""

import os
import re
import subprocess
import tempfile
import time
import logging
import requests
import pandas as pd
import json
import openpyxl
from pathlib import Path
from typing import List, Optional, Dict, Tuple
from urllib.parse import urlparse

# OCR deps (optional but recommended)
try:
    from PIL import Image
    import pytesseract
    OCR_AVAILABLE = True
except Exception:
    OCR_AVAILABLE = False

# Whisper STT - No longer used (switched to frame extraction for videos)

# Selenium imports
try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import TimeoutException, NoSuchElementException
    SELENIUM_AVAILABLE = True
except Exception:
    SELENIUM_AVAILABLE = False

# Undetected ChromeDriver (for bypassing bot detection)
try:
    import undetected_chromedriver as uc
    UNDETECTED_CHROME_AVAILABLE = True
except Exception:
    UNDETECTED_CHROME_AVAILABLE = False

# OpenAI API
try:
    import openai
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except Exception:
    OPENAI_AVAILABLE = False

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ----------------------------- Configuration -----------------------------------
AI_BRANDS = [
    "Google Gemini", "Microsoft Copilot", "Anthropic", "Adobe Firefly",
    "Adobe GenStudio", "Perplexity", "OpenAI", "Agentforce", "Einstein",
    "Apple Intelligence", "Grok", "Deepseek", "Google Deepmind Veo", "Alexa Plus"
]
AI_BRANDS_UPPER = [b.upper() for b in AI_BRANDS]

# Broader AI terms for classification
AI_TERMS = [
    r"\bAI\b", r"\bA\.I\.\b",
    r"\bartificial intelligence\b", r"\bgenerative ai\b",
    r"\bgenai\b", r"\blarge language model(s)?\b", r"\bllm(s)?\b",
    r"\bmachine learning\b", r"\bml model(s)?\b",
    r"\bautonomous agent(s)?\b", r"\bvector search\b", r"\brag\b",
    r"\bvision(-|\s)?language\b", r"\bmulti(-|\s)?modal\b",
    r"\btext(-|\s)?to(-|\s)?image\b", r"\btext(-|\s)?to(-|\s)?video\b",
    r"\bchatbot\b", r"\bco(pilot|pilot)\b", r"\bgen(erative)? model(s)?\b",
    r"\btransformer(s)?\b"
]
AI_TERMS_RE = re.compile("|".join(AI_TERMS), flags=re.IGNORECASE)

class AIDetectionPipeline:
    """Complete AI detection pipeline with Vivvix integration."""
    
    def __init__(self, config_file: str = "config.json", temp_media_dir: str = "temporary_media"):
        """
        Initialize the AI detection pipeline.
        
        Args:
            config_file: Path to configuration file with credentials
            temp_media_dir: Directory for temporary media files
        """
        self.config_file = config_file
        self.temp_media_dir = Path(temp_media_dir)
        self.temp_media_dir.mkdir(exist_ok=True)
        
        # Load configuration
        self.config = self._load_config()
        
        # Initialize OpenAI client
        self.openai_client = None
        if OPENAI_AVAILABLE and self.config.get('openai_api_key'):
            self.openai_client = OpenAI(api_key=self.config.get('openai_api_key', ''))
        
        # Vivvix URLs
        self.base_url = "https://app.vivvix.com/360/KMI/IntelliDrive/ApplUI/Spas/Creatives/CreativesViewerPage.aspx?.pl=CreativeViewer&.noReturnTo=1#/CreativesViewer"
        self.auth_url = "https://auth.vivvix.com/login?client_id=4l7i1ck2nr7ni653nfln2v576a&redirect_uri=https%3A%2F%2Fapp.vivvix.com%2F360%2FKMI%2FIntelliDrive%2FApplUI%2FSecurity%2FLoginFromOIDC.aspx&response_type=code&scope=openid%20profile%20email%20aws.cognito.signin.user.admin&code_challenge=iiIlv70dFHcdOOA9CJFL26IlBq1ItxkOuj43u7mWfHI&code_challenge_method=S256&state=OpenIdConnect.AuthenticationProperties%3DwyeIRxJ8HUrg75KUCL7EoMuPVxh63tzsUqfiNFhH6iObU8he-ZK-EHDhhZzZBto0bllTvIpmbScRTr6-10k79opUQT31K_CwDBhAqVCpqrnl3OimkeBS1vDps6MbPQkbKveiOahg3bOSeLTgFKroWxC3jA6D09kYi4qVt1494GfM2yLG-qWwSBJpFaF-PQdNUr3AVvefZyHXdBhINJ3esSsldUqQLH0jWjMofvJUwIqQnIiqeV17xCs9rxjsZz2w2ImvJGQNKqd0rY7uClH1KUYcBP_bT5xxEw355C4XfUspUpUmz3RsPhUy8GoU3a-B44lJOGRSRnm9iND0m7ehv3BaHPaf2lNfOe9AJygUk7zqABpTza7Oyo3P-iTXefU7qwxgy73D7ovumgG2ACX4Y30MeotI-2SxCKg-ZUHaON-HoOdIa9S8_eTIhWIb6v2xJNSGyBF7LRI5FPfQcdo1WPoBIqilTTkIbgA-aU5gvzIxx2zZd99af9ynKfeKCgH-IR_uVwv955dM8l--1HSs8rol3Nx2iCWYk89-Ibzspi_aWoU_Ip0-UKSrvRboXgDrW6KHmzmU1DWyZU3FtxFDrDQ4-9ZS5tfnkhhEjgIZP0ymaPXWV_G-hhky6sNuR67XIhuQL5PzbnwmhIA6uZakm7eBA7t_8KR7ZmIJJEMMU0HVw3rB-Nx9-5Fq_lseHDeT2Ma7l0YTvmVOt6ljH8LtG6UVRa1tA_rKUbBFrGMe-lY&response_mode=form_post&nonce=638908493989376354.MDg4NGUzMTItNzQ3OS00YjM5LWEwNGYtM2MzMjkxNjMzZmExMmYzOWY3MDYtZTY4Yi00ZDQ5LTlmZGEtZWJlMTBiNjUxODg3&x-client-SKU=ID_NET461&x-client-ver=5.3.0.0"
        
        # Browser setup
        self.driver = None
        self.vivvix_initialized = False
    
    def _load_config(self) -> Dict:
        """Load configuration from JSON file with multiple path fallbacks."""
        import os
        
        # Get current working directory for debugging
        cwd = os.getcwd()
        logger.info(f"Current working directory: {cwd}")
        
        # Try multiple possible paths
        possible_paths = [
            self.config_file,  # Original path
            os.path.join(cwd, self.config_file),  # Relative to CWD
            os.path.abspath(self.config_file),  # Absolute path
            os.path.join("/app", self.config_file),  # Docker container path
            os.path.join("/app", "permissions", "config.json"),  # Docker permissions path
        ]
        
        # If config_file is relative, also try common locations
        if not os.path.isabs(self.config_file):
            possible_paths.extend([
                os.path.join(cwd, "permissions", "config.json"),
                os.path.join(cwd, "config.json"),
            ])
        
        config = {}
        loaded_path = None
        
        for path in possible_paths:
            try:
                if os.path.exists(path):
                    logger.info(f"Attempting to load config from: {path}")
                    with open(path, 'r') as f:
                        config = json.load(f)
                    loaded_path = path
                    logger.info(f"Configuration loaded successfully from: {path}")
                    
                    # Validate required fields
                    required_fields = ['username', 'password']
                    missing_fields = [field for field in required_fields if not config.get(field)]
                    if missing_fields:
                        logger.warning(f"Config loaded but missing fields: {missing_fields}")
                    else:
                        logger.info("Config validation: All required fields present")
                    
                    break
                else:
                    logger.debug(f"Config file not found at: {path}")
            except Exception as e:
                logger.debug(f"Failed to load config from {path}: {e}")
                continue
        
        if not config:
            logger.error(f"Failed to load config from any of these paths: {possible_paths}")
            logger.error("Please ensure config.json exists with Vivvix credentials")
        elif not loaded_path:
            logger.error("Config loaded but path not recorded")
        
        return config
    
    def _setup_browser(self) -> bool:
        """Set up Chrome browser with undetected-chromedriver for better bot detection bypass."""
        logger.info("=" * 60)
        logger.info("Setting up Chrome browser...")
        logger.info("=" * 60)
        
        if not SELENIUM_AVAILABLE:
            logger.warning("Selenium not available, skipping browser setup")
            return False
            
        try:
            # Use undetected-chromedriver if available (better for bypassing bot detection)
            if UNDETECTED_CHROME_AVAILABLE:
                logger.info("Using undetected-chromedriver for better bot detection bypass")
                
                # Prepare options for undetected-chromedriver
                options = uc.ChromeOptions()
                
                # Headless mode - DISABLED for local development (browser will be visible)
                # Uncomment the line below to enable headless mode for Cloud Run
                # options.add_argument("--headless=new")
                
                # Determine if we're in a headless/cloud environment
                is_headless = os.getenv("HEADLESS", "false").lower() == "true" or os.path.exists("/.dockerenv")
                
                if is_headless:
                    # Performance optimizations (required for Cloud Run/Docker)
                    logger.info("Running in headless/cloud environment - applying Cloud Run optimizations")
                    options.add_argument("--no-sandbox")
                    options.add_argument("--disable-dev-shm-usage")
                    options.add_argument("--disable-gpu")
                    options.add_argument("--single-process")
                    options.add_argument("--disable-software-rasterizer")
                else:
                    # Local development - minimal optimizations to allow browser to open
                    logger.info("Running in local development mode - browser window will be visible")
                    # Only add essential options that don't prevent browser from opening
                    options.add_argument("--disable-dev-shm-usage")  # Helps with memory issues
                
                # Common options for both environments
                options.add_argument("--disable-extensions")
                options.add_argument("--disable-plugins")
                options.add_argument("--disable-images")
                options.add_argument("--disable-web-security")
                options.add_argument("--disable-features=VizDisplayCompositor")
                options.add_argument("--disable-background-timer-throttling")
                options.add_argument("--disable-backgrounding-occluded-windows")
                options.add_argument("--disable-renderer-backgrounding")
                
                # Browser configuration
                options.add_argument("--window-size=1920,1080")
                options.add_argument("--disable-infobars")
                options.add_argument("--disable-notifications")
                options.add_argument("--lang=en-US,en")
                
                # Initialize undetected-chromedriver
                # Note: undetected-chromedriver handles anti-detection automatically
                try:
                    # Let undetected-chromedriver auto-detect Chrome version
                    # For Cloud Run/Docker, try to detect Chrome version explicitly
                    # This helps avoid auto-detection issues in containerized environments
                    chrome_driver_path = None
                    version_main = None
                    
                    # Check if we're in Docker/Cloud Run environment
                    if os.path.exists("/usr/local/bin/chromedriver"):
                        chrome_driver_path = "/usr/local/bin/chromedriver"
                        logger.info("Using system ChromeDriver at /usr/local/bin/chromedriver")
                    
                    # Try to detect Chrome version for better compatibility
                    try:
                        import subprocess
                        chrome_version_output = subprocess.check_output(
                            ['google-chrome', '--version'], 
                            stderr=subprocess.STDOUT
                        ).decode('utf-8')
                        chrome_major_version = int(chrome_version_output.split()[2].split('.')[0])
                        version_main = chrome_major_version
                        logger.info(f"Detected Chrome major version: {chrome_major_version}")
                    except Exception as ve:
                        logger.warning(f"Could not detect Chrome version: {ve}, using auto-detection")
                    
                    # Determine headless mode based on environment
                    is_headless_env = os.getenv("HEADLESS", "false").lower() == "true" or os.path.exists("/.dockerenv")
                    headless_mode = is_headless_env  # False for local dev, True for cloud
                    
                    logger.info(f"Initializing Chrome browser (headless={headless_mode})...")
                    self.driver = uc.Chrome(
                        options=options,
                        version_main=version_main,  # Explicit version if detected, None for auto
                        driver_executable_path=chrome_driver_path or self.config.get("chrome_driver_path"),
                        headless=headless_mode,  # False to show browser window, True for headless
                        use_subprocess=True  # Use subprocess for better compatibility
                    )
                    logger.info(f"✅ Undetected-chromedriver initialized successfully (headless={headless_mode})")
                    logger.info("Browser window should now be visible (if headless=False)")
                except Exception as e:
                    logger.warning(f"Failed to initialize undetected-chromedriver: {e}")
                    logger.info("Falling back to standard Selenium Chrome driver")
                    # Fall through to standard Selenium setup
                    raise
            else:
                # Fallback to standard Selenium Chrome if undetected-chromedriver not available
                logger.warning("undetected-chromedriver not available, using standard Selenium Chrome")
                raise ImportError("undetected-chromedriver not available")
            
            # Set longer timeouts for login
            self.driver.set_page_load_timeout(60)
            self.driver.implicitly_wait(10)
            
            # Verify browser is actually running
            try:
                current_url = self.driver.current_url
                logger.info(f"Browser is running. Current URL: {current_url}")
            except Exception as e:
                logger.warning(f"Could not get current URL (browser may still be initializing): {e}")
            
            logger.info("=" * 60)
            logger.info("✅ Browser setup completed successfully with undetected-chromedriver")
            logger.info("Browser window should be visible now!")
            logger.info("=" * 60)
            return True
            
        except Exception as e:
            # Fallback to standard Selenium Chrome driver
            logger.warning(f"Undetected-chromedriver setup failed: {e}, falling back to standard Selenium")
            try:
                chrome_options = Options()
                
                # Determine if we're in a headless/cloud environment
                is_headless = os.getenv("HEADLESS", "false").lower() == "true" or os.path.exists("/.dockerenv")
                
                if is_headless:
                    # Headless mode for Cloud Run
                    chrome_options.add_argument("--headless=new")
                    logger.info("Using headless mode for Cloud Run")
                else:
                    logger.info("Running in local development mode - browser window will be visible")
                
                # CRITICAL: Anti-bot detection measures (required for OAuth/OIDC login flows)
                chrome_options.add_argument("--disable-blink-features=AutomationControlled")
                chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
                chrome_options.add_experimental_option('useAutomationExtension', False)
                
                # Performance optimizations (required for Cloud Run)
                chrome_options.add_argument("--no-sandbox")
                chrome_options.add_argument("--disable-dev-shm-usage")
                chrome_options.add_argument("--disable-gpu")
                chrome_options.add_argument("--disable-extensions")
                chrome_options.add_argument("--disable-plugins")
                chrome_options.add_argument("--disable-images")
                chrome_options.add_argument("--disable-web-security")
                chrome_options.add_argument("--disable-features=VizDisplayCompositor")
                
                # Cloud Run specific optimizations
                chrome_options.add_argument("--single-process")
                chrome_options.add_argument("--disable-software-rasterizer")
                chrome_options.add_argument("--disable-background-timer-throttling")
                chrome_options.add_argument("--disable-backgrounding-occluded-windows")
                chrome_options.add_argument("--disable-renderer-backgrounding")
                
                # User agent
                chrome_options.add_argument("--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
                chrome_options.add_argument("--lang=en-US,en")
                chrome_options.add_argument("--window-size=1920,1080")
                chrome_options.add_argument("--disable-infobars")
                chrome_options.add_argument("--disable-notifications")
                chrome_options.page_load_strategy = 'eager'
                
                # Initialize driver
                if self.config.get("chrome_driver_path"):
                    self.driver = webdriver.Chrome(service=Service(self.config["chrome_driver_path"]), options=chrome_options)
                else:
                    self.driver = webdriver.Chrome(options=chrome_options)
                
                # Execute script to remove webdriver property (anti-detection)
                self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
                    'source': '''
                        Object.defineProperty(navigator, 'webdriver', {
                            get: () => undefined
                        });
                        window.navigator.chrome = {
                            runtime: {}
                        };
                        Object.defineProperty(navigator, 'plugins', {
                            get: () => [1, 2, 3, 4, 5]
                        });
                        Object.defineProperty(navigator, 'languages', {
                            get: () => ['en-US', 'en']
                        });
                    '''
                })
                
                # Set longer timeouts for login
                self.driver.set_page_load_timeout(60)
                self.driver.implicitly_wait(10)
                
                # Verify browser is actually running
                try:
                    current_url = self.driver.current_url
                    logger.info(f"Browser is running. Current URL: {current_url}")
                except Exception as e:
                    logger.warning(f"Could not get current URL (browser may still be initializing): {e}")
                
                logger.info("=" * 60)
                logger.info("✅ Browser setup completed successfully with standard Selenium (fallback)")
                logger.info("Browser window should be visible now!")
                logger.info("=" * 60)
                return True
                
            except Exception as fallback_error:
                logger.error("=" * 60)
                logger.error(f"❌ Browser setup failed (both undetected-chromedriver and fallback)")
                logger.error(f"Error: {fallback_error}")
                logger.error("=" * 60)
                import traceback
                logger.error(f"Full traceback:\n{traceback.format_exc()}")
                return False
    
    def _find_login_element(self, element_type: str):
        """Find login form elements using various selectors."""
        selectors = {
            "username": [
                "#signInFormUsername",
                "//input[@id='signInFormUsername']",
                "//input[@name='username']",
                "//input[@type='text']",
                "//input[@type='email']"
            ],
            "password": [
                "#signInFormPassword",
                "//input[@id='signInFormPassword']",
                "//input[@type='password']",
                "//input[@name='password']"
            ],
            "button": [
                "//input[@name='signInSubmitButton']",
                "//input[@type='submit']",
                "//button[@type='submit']"
            ]
        }
        
        for selector in selectors.get(element_type, []):
            try:
                if selector.startswith("#"):
                    element = self.driver.find_element(By.CSS_SELECTOR, selector)
                else:
                    element = self.driver.find_element(By.XPATH, selector)
                
                # Try to interact with the element to see if it's accessible
                try:
                    element.get_attribute("id") or element.get_attribute("name") or element.get_attribute("type")
                    logger.info(f"Found {element_type} element with selector: {selector}")
                    return element
                except Exception as e:
                    logger.info(f"Found {element_type} element but it's not accessible: {selector} - {e}")
                    continue
                    
            except NoSuchElementException:
                continue
        
        logger.warning(f"No {element_type} element found with any selector")
        return None
    
    def initialize_vivvix(self) -> bool:
        """Initialize Vivvix platform login."""
        if not SELENIUM_AVAILABLE:
            logger.warning("Selenium not available, skipping Vivvix initialization")
            return False
            
        # Validate credentials before attempting login
        username = self.config.get("username", "")
        password = self.config.get("password", "")
        
        if not username or not password:
            logger.error("Vivvix credentials not found in config")
            logger.error(f"Username present: {bool(username)}, Password present: {bool(password)}")
            logger.error("Please ensure 'username' and 'password' are set in config.json")
            return False
        
        logger.info(f"Attempting to login to MediaRadar Vivvix with username: {username[:3]}***")
            
        try:
            # Setup browser if not already done
            if not self.driver:
                logger.info("Browser not initialized yet. Setting up browser now...")
                if not self._setup_browser():
                    logger.error("❌ Failed to setup browser")
                    return False
                # Give browser a moment to fully initialize and show window
                time.sleep(2)
                logger.info("Browser setup complete. Window should be visible.")
            else:
                logger.info("Browser already initialized")
            
            # Navigate to authentication page
            logger.info(f"Navigating to authentication page: {self.auth_url}")
            self.driver.get(self.auth_url)
            
            # Wait for page to load with explicit wait
            try:
                WebDriverWait(self.driver, 20).until(
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
                logger.info("Page loaded, waiting for login form...")
            except TimeoutException:
                logger.warning("Page load timeout, continuing anyway...")
            
            # Additional wait for dynamic content
            time.sleep(5)
            
            # Check if we're on login page
            current_url = self.driver.current_url.lower()
            logger.info(f"Current URL after navigation: {current_url}")
            
            if 'login' in current_url or 'auth' in current_url:
                logger.info("Login page detected via URL")
                logger.info("Login required, looking for login form...")
                
                # Wait for login form to be present with explicit waits
                try:
                    WebDriverWait(self.driver, 20).until(
                        EC.presence_of_element_located((By.ID, "signInFormUsername"))
                    )
                    logger.info("Login form detected on page")
                except TimeoutException:
                    logger.warning("Login form not found with standard selector, trying alternatives...")
                
                # Look for login form elements with retries
                max_retries = 3
                for attempt in range(max_retries):
                    username_field = self._find_login_element("username")
                    password_field = self._find_login_element("password")
                    login_button = self._find_login_element("button")
                    
                    if all([username_field, password_field, login_button]):
                        logger.info(f"Login form elements found on attempt {attempt + 1}")
                        break
                    else:
                        logger.warning(f"Login form elements not found on attempt {attempt + 1}, retrying...")
                        time.sleep(3)
                
                if not all([username_field, password_field, login_button]):
                    logger.error("Login form elements not found after multiple attempts")
                    logger.error(f"Page source snippet: {self.driver.page_source[:500]}")
                    return False
                
                logger.info("Login form elements found, proceeding with login...")
                
                # Fill in username and password using multiple methods (JavaScript + direct input)
                logger.info("Filling in username...")
                try:
                    # Try JavaScript first (more reliable in headless)
                    self.driver.execute_script("arguments[0].focus(); arguments[0].value = arguments[1];", 
                                               username_field, username)
                    # Also try direct input as fallback
                    username_field.clear()
                    username_field.send_keys(username)
                except Exception as e:
                    logger.warning(f"Username fill method 1 failed: {e}, trying alternative...")
                    self.driver.execute_script("arguments[0].value = arguments[1];", username_field, username)
                
                logger.info("Filling in password...")
                try:
                    # Try JavaScript first
                    self.driver.execute_script("arguments[0].focus(); arguments[0].value = arguments[1];", 
                                               password_field, password)
                    # Also try direct input as fallback
                    password_field.clear()
                    password_field.send_keys(password)
                except Exception as e:
                    logger.warning(f"Password fill method 1 failed: {e}, trying alternative...")
                    self.driver.execute_script("arguments[0].value = arguments[1];", password_field, password)
                
                # Wait a moment for form to register values
                time.sleep(2)
                
                # Submit login form using multiple methods
                logger.info("Submitting login form...")
                try:
                    # Try JavaScript click first
                    self.driver.execute_script("arguments[0].click();", login_button)
                except Exception as e:
                    logger.warning(f"JavaScript click failed: {e}, trying direct click...")
                    login_button.click()
                
                # Wait for login to complete and redirect with explicit waits
                logger.info("Waiting for login to complete and redirect...")
                
                # Wait for URL to change from login page (max 30 seconds)
                try:
                    WebDriverWait(self.driver, 30).until(
                        lambda d: 'login' not in d.current_url.lower() and 'auth' not in d.current_url.lower()
                    )
                    logger.info("Redirect detected, checking if login was successful...")
                except TimeoutException:
                    logger.warning("Timeout waiting for redirect, checking current state...")
                
                # Additional short wait for page to stabilize
                time.sleep(2)
                
                # Check if login was successful
                current_url = self.driver.current_url
                logger.info(f"Current URL after login: {current_url}")
                
                if 'app.vivvix.com' in current_url and 'login' not in current_url.lower():
                    logger.info("Login successful - redirected to app")
                    self.vivvix_initialized = True
                    return True
                elif 'error' in current_url.lower() or 'failed' in current_url.lower():
                    logger.error(f"Login failed - error page detected: {current_url}")
                    return False
                else:
                    logger.warning(f"Login status unclear - still on: {current_url}")
                    # Check if we can access app features (better validation)
                    try:
                        # Try to find any app-specific element to confirm we're logged in
                        WebDriverWait(self.driver, 5).until(
                            lambda d: 'app.vivvix.com' in d.current_url
                        )
                        logger.info("Confirmed on app domain - login likely successful")
                        self.vivvix_initialized = True
                        return True
                    except TimeoutException:
                        logger.error("Login failed - could not confirm app access")
                    return False
            else:
                logger.info("Already on app page, login may not be required")
                self.vivvix_initialized = True
                return True
                
        except Exception as e:
            logger.error(f"Login failed: {e}")
            return False
    
    def extract_media_from_creative_page(self, creative_url: str) -> Dict:
        """Extract media information from a creative detail page."""
        if not self.vivvix_initialized:
            return {
                'preview_text': '',
                'preview_html': '',
                'video_urls': [],
                'image_urls': [],
                'page_url': creative_url,
                'extraction_successful': False,
                'error': 'Vivvix not initialized'
            }
        
        try:
            logger.info(f"Extracting media from creative page: {creative_url}")
            
            # Navigate to the creative page
            self.driver.get(creative_url)
            
            # Wait for page to load with multiple wait strategies
            try:
                WebDriverWait(self.driver, 15).until(
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
            except TimeoutException:
                logger.warning(f"Page load timeout for {creative_url}, continuing anyway...")
            
            # Additional wait for dynamic content
            time.sleep(3)
            
            # Try multiple selectors to find the creative preview element
            creative_preview = None
            selectors_to_try = [
                "#mat-tab-content-0-0 > div > div > div.x-creative__preview",  # Original selector
                ".x-creative__preview",  # Simpler class selector
                "[class*='creative__preview']",  # Partial class match
                "[class*='creative-preview']",  # Alternative naming
                "[id*='creative']",  # ID containing creative
                "div[class*='preview']",  # Any div with preview in class
                "iframe[src*='creative']",  # Iframe containing creative
            ]
            
            for selector in selectors_to_try:
                try:
                    creative_preview = WebDriverWait(self.driver, 5).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, selector))
                    )
                    logger.info(f"Found creative preview element using selector: {selector}")
                    break
                except (TimeoutException, NoSuchElementException):
                    continue
            
            # If still not found, try to get page source and look for media in the entire page
            if not creative_preview:
                logger.warning(f"Creative preview element not found with standard selectors for: {creative_url}")
                logger.info("Attempting to extract media from entire page source...")
                
                # Get the entire page source as fallback
                page_source = self.driver.page_source
                preview_html = page_source
                preview_text = self.driver.find_element(By.TAG_NAME, "body").text
                
                # Extract media URLs from entire page
                video_urls = []
                image_urls = []
                
                # Look for video source URLs in entire page
                if 'source src=' in preview_html:
                    source_matches = re.findall(r'source src="([^"]+)"', preview_html)
                    for url in source_matches:
                        if url not in video_urls:
                            video_urls.append(url)
                
                # Look for evaliant URLs
                if 'evaliant.net' in preview_text:
                    evaliant_matches = re.findall(r'https://www\.evaliant\.net/creatives/[^\s]+', preview_text)
                    for url in evaliant_matches:
                        if url not in video_urls:
                            video_urls.append(url)
                
                # Extract image URLs from the entire page HTML
                if 'CreativeViewer.axd' in preview_html:
                    image_matches = re.findall(r'([^"\s]+CreativeViewer\.axd[^"\s]*)', preview_html)
                    for url in image_matches:
                        if url.startswith('/'):
                            full_url = f"https://app.vivvix.com{url}"
                        else:
                            full_url = url
                        if full_url not in image_urls:
                            image_urls.append(full_url)
                
                # Also look for any img src attributes in entire page
                img_src_matches = re.findall(r'<img[^>]+src="([^"]+)"', preview_html)
                for url in img_src_matches:
                    # Handle relative URLs
                    if url.startswith('/'):
                        full_url = f"https://app.vivvix.com{url}"
                    elif not url.startswith('http'):
                        # Handle URLs that start with /360/ or other relative paths
                        full_url = f"https://app.vivvix.com{url}" if url.startswith('/') else f"https://app.vivvix.com/{url}"
                    else:
                        full_url = url
                    if full_url not in image_urls and ('CreativeViewer' in full_url or 'creative' in full_url.lower()):
                        image_urls.append(full_url)
                
                # If we found any media, consider it successful
                if video_urls or image_urls or preview_text.strip():
                    logger.info(f"Extracted media from page source: {len(video_urls)} videos, {len(image_urls)} images")
                    return {
                        'preview_text': preview_text,
                        'preview_html': preview_html,
                        'video_urls': video_urls,
                        'image_urls': image_urls,
                        'page_url': creative_url,
                        'extraction_successful': True,
                        'error': None
                    }
                else:
                    logger.warning(f"No media found in page source for: {creative_url}")
                    return {
                        'preview_text': '',
                        'preview_html': '',
                        'video_urls': [],
                        'image_urls': [],
                        'page_url': creative_url,
                        'extraction_successful': False,
                        'error': 'Creative preview element not found and no media in page source'
                    }
            
            # If we found the preview element, proceed with original logic
            # Extract text content
            try:
                preview_text = creative_preview.text if creative_preview else ""
                preview_html = creative_preview.get_attribute('innerHTML') if creative_preview else ""
            except Exception as e:
                logger.warning(f"Error extracting text/HTML from preview element: {e}")
                preview_text = ""
                preview_html = ""
            
            # Safety check - ensure preview_html is not None
            if preview_html is None:
                preview_html = ""
                
            # Look for video source URLs
            video_urls = []
            if 'source src=' in preview_html:
                source_matches = re.findall(r'source src="([^"]+)"', preview_html)
                for url in source_matches:
                    if url not in video_urls:
                        video_urls.append(url)
            
            # Look for evaliant URLs
            if 'evaliant.net' in preview_text:
                evaliant_matches = re.findall(r'https://www\.evaliant\.net/creatives/[^\s]+', preview_text)
                for url in evaliant_matches:
                    if url not in video_urls:
                        video_urls.append(url)
            
            # Extract image URLs from the HTML content
            image_urls = []
            
            # Look for image URLs in the HTML
            if 'CreativeViewer.axd' in preview_html:
                # Extract URLs that contain CreativeViewer.axd (these are image files)
                image_matches = re.findall(r'([^"\s]+CreativeViewer\.axd[^"\s]*)', preview_html)
                for url in image_matches:
                    # Convert relative URLs to absolute URLs
                    if url.startswith('/'):
                        full_url = f"https://app.vivvix.com{url}"
                    else:
                        full_url = url
                    if full_url not in image_urls:
                        image_urls.append(full_url)
            
            # Also look for any img src attributes
            img_src_matches = re.findall(r'<img[^>]+src="([^"]+)"', preview_html)
            for url in img_src_matches:
                # Handle relative URLs
                if url.startswith('/'):
                    full_url = f"https://app.vivvix.com{url}"
                elif not url.startswith('http'):
                    # Handle URLs that start with /360/ or other relative paths
                    full_url = f"https://app.vivvix.com{url}" if url.startswith('/') else f"https://app.vivvix.com/{url}"
                else:
                    full_url = url
                if full_url not in image_urls:
                    image_urls.append(full_url)
            
            logger.info(f"Found {len(video_urls)} video URLs and {len(image_urls)} image URLs")
            
            return {
                'preview_text': preview_text,
                'preview_html': preview_html,
                'video_urls': video_urls,
                'image_urls': image_urls,
                'page_url': creative_url,
                'extraction_successful': True,
                'error': None
            }
                
        except Exception as e:
            logger.error(f"Error extracting media from {creative_url}: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return {
                'preview_text': '',
                'preview_html': '',
                'video_urls': [],
                'image_urls': [],
                'page_url': creative_url,
                'extraction_successful': False,
                'error': str(e)
            }
        
        # Final safety return - should never reach here, but ensures we never return None
        logger.error(f"Unexpected code path in extract_media_from_creative_page for {creative_url}")
        return {
            'preview_text': '',
            'preview_html': '',
            'video_urls': [],
            'image_urls': [],
            'page_url': creative_url,
            'extraction_successful': False,
            'error': 'Unexpected code path - no return statement executed'
        }
    
    def download_media_from_url(self, media_url: str, filename: str) -> Optional[str]:
        """Download media from the given URL."""
        try:
            logger.info(f"Downloading media from: {media_url}")
            
            # Create session with headers
            session = requests.Session()
            session.headers.update({
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
            })
            
            # Download the media file
            response = session.get(media_url, stream=True, timeout=30)
            response.raise_for_status()
            
            filepath = self.temp_media_dir / filename
            
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            logger.info(f"Successfully downloaded: {filename}")
            return str(filepath)
            
        except Exception as e:
            logger.error(f"Failed to download media from {media_url}: {e}")
            return None
    
    def detect_ai_content_with_openai(self, text_content: str) -> bool:
        """Use OpenAI API to detect if content is AI-related."""
        if not self.openai_client or not text_content or not text_content.strip():
            return False
        
        try:
            prompt = f"""
            Analyze the following text content from an advertisement and determine if it is related to AI (Artificial Intelligence) technology, products, or services.
            
            Consider these indicators:
            - Mentions of AI, artificial intelligence, machine learning, ML, deep learning
            - References to AI-powered features, capabilities, or tools
            - AI company names or products (OpenAI, ChatGPT, Google Gemini, Microsoft Copilot, etc.)
            - AI-related terminology (neural networks, algorithms, automation, intelligent, smart, etc.)
            - AI use cases (content generation, analysis, assistance, automation, etc.)
            
            Text content: "{text_content[:2000]}"  # Limit to 2000 chars for API
            
            Respond with only "YES" if the content is AI-related, or "NO" if it is not AI-related.
            """
            
            response = self.openai_client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "You are an expert at analyzing advertisement content to identify AI-related themes and technologies."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=10,
                temperature=0.1
            )
            
            result = response.choices[0].message.content.strip().upper()
            is_ai = result == "YES"
            
            logger.info(f"OpenAI AI detection result: {result} for text: {text_content[:100]}...")
            return is_ai
            
        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            return False
    
    def close_browser(self):
        """Close the browser."""
        if self.driver:
            self.driver.quit()
            self.driver = None

# ------------------------- Helper Functions ----------------------
def text_is_ai(text: str, product_hint: str = "") -> bool:
    """
    Enhanced AI detection using comprehensive term matching.
    Handles OCR errors and common misspellings.
    """
    if not text:
        return False
    
    t = text.upper()
    
    # Normalize common OCR errors
    # Replace common OCR mistakes that might hide AI terms
    t_normalized = t
    # "A1" is often misread as "AI" in OCR, but also check for actual "AI"
    # "AL" can be misread from "AI"
    # "A|" or "A]" can be misread from "AI"
    
    # 1) Direct AI keyword detection (with word boundaries)
    # Check for " AI " with spaces, and also standalone "AI" at word boundaries
    if re.search(r'\bAI\b', t):
        return True
    
    # Check for "A.I." or "A. I." variations
    if re.search(r'\bA\.?\s?I\.?\b', t):
        return True
    
    # 2) Check AI terms regex (already comprehensive)
    if AI_TERMS_RE.search(text):
        return True
    
    # 3) Check for AI brands in text
    for brand in AI_BRANDS_UPPER:
        if brand in t:
            return True
    
    # 4) Check for AI brands in product hint
    if product_hint:
        product_upper = product_hint.upper()
        for brand in AI_BRANDS_UPPER:
            if brand in product_upper:
                return True
    
    # 5) Additional AI-related terms that might appear in ads
    additional_ai_terms = [
        r'\bCHATGPT\b', r'\bGPT\b', r'\bGEMINI\b', r'\bCLAUDE\b',
        r'\bCOPILOT\b', r'\bPERPLEXITY\b', r'\bGROK\b', r'\bCHATBOT\b',
        r'\bASSISTANT\b', r'\bAUTOMATION\b', r'\bNEURAL\b', r'\bALGORITHM\b',
        r'\bGENERATIVE\b', r'\bLLM\b', r'\bGPT-\d+\b', r'\bGPT\s*\d+\b',
        r'\bDALL[E-]?\b', r'\bMIDJOURNEY\b', r'\bSTABLE\s*DIFFUSION\b',
        r'\bFIREFLY\b', r'\bGENSTUDIO\b', r'\bDEEPSEEK\b', r'\bDEEPMIND\b',
        r'\bVEO\b', r'\bSORA\b', r'\bRUNWAY\b', r'\bPIKA\b'
    ]
    
    for pattern in additional_ai_terms:
        if re.search(pattern, t, re.IGNORECASE):
            return True
    
    # 6) Check for common AI phrases in advertising
    ai_phrases = [
        'POWERED BY AI', 'AI POWERED', 'AI-POWERED', 'AI DRIVEN', 'AI-DRIVEN',
        'BUILT WITH AI', 'AI BUILT', 'USING AI', 'AI TECHNOLOGY',
        'ARTIFICIAL INTELLIGENCE', 'MACHINE LEARNING', 'DEEP LEARNING',
        'GENERATIVE AI', 'GEN AI', 'GENAI', 'GENERATIVE ARTIFICIAL INTELLIGENCE'
    ]
    
    for phrase in ai_phrases:
        if phrase in t:
            return True
    
    return False

def ocr_image(path: str) -> str:
    """
    Extract text from image using OCR with enhanced preprocessing.
    Handles corrupted images gracefully and uses better OCR config for advertising text.
    """
    if not OCR_AVAILABLE:
        return ""
    
    try:
        # Check if file exists and is readable
        if not Path(path).exists():
            logger.debug(f"Image file not found: {path}")
            return ""
        
        # Try to open and validate image
        try:
            img = Image.open(path)
            img.verify()  # Verify it's a valid image
        except Exception as e:
            logger.debug(f"Invalid or corrupted image file {path}: {e}")
            return ""
        
        # Reopen image after verification (verify() closes the file)
        img = Image.open(path)
        
        # Preprocess image for better OCR accuracy
        # Convert to grayscale if needed (OCR works better on grayscale)
        if img.mode != 'L':
            img = img.convert('L')
        
        # Try multiple OCR configurations for better results
        # PSM 6: Assume uniform block of text (good for ads with clear text blocks)
        # PSM 11: Sparse text (good for ads with text scattered around)
        # PSM 7: Treat image as single text line
        configs = [
            r'--oem 3 --psm 6',  # Uniform block of text
            r'--oem 3 --psm 11',  # Sparse text
            r'--oem 3 --psm 7',   # Single text line
        ]
        
        best_text = ""
        for config in configs:
            try:
                text = pytesseract.image_to_string(img, config=config).strip()
                if len(text) > len(best_text):
                    best_text = text
            except Exception as e:
                logger.debug(f"OCR config {config} failed for {path}: {e}")
                continue
        
        return best_text
        
    except Exception as e:
        logger.debug(f"OCR failed for {path}: {e}")
        return ""

def has_ffmpeg() -> bool:
    """Check if ffmpeg is available."""
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return True
    except Exception:
        return False

def extract_frames_from_video(video_path: str, output_dir: str, num_frames: int = 3) -> List[str]:
    """
    Extract frames from video using ffmpeg for OCR analysis.
    Much faster than audio transcription!
    
    Args:
        video_path: Path to video file
        output_dir: Directory to save frames
        num_frames: Number of frames to extract (evenly spaced)
    
    Returns:
        List of paths to extracted frame images
    """
    if not has_ffmpeg():
        return []
    
    try:
        frame_paths = []
        
        # Get video duration first
        duration_cmd = [
            "ffmpeg", "-i", video_path, "-hide_banner", "-f", "null", "-"
        ]
        result = subprocess.run(
            duration_cmd, 
            stderr=subprocess.PIPE, 
            stdout=subprocess.PIPE,
            check=False,
            text=True
        )
        
        # Extract duration from stderr
        duration_sec = 5.0  # Default to 5 seconds
        for line in result.stderr.split('\n'):
            if 'Duration: ' in line:
                # Format: Duration: 00:00:15.23, start: 0.000000, bitrate: 1234 kb/s
                match = re.search(r'Duration: (\d+):(\d+):(\d+\.\d+)', line)
                if match:
                    h, m, s = match.groups()
                    duration_sec = int(h) * 3600 + int(m) * 60 + float(s)
                    break
        
        # Extract frames evenly spaced throughout video
        for i in range(num_frames):
            timestamp = (duration_sec / (num_frames + 1)) * (i + 1)
            
            # Extract frame at timestamp
            frame_filename = f"frame_{i}.jpg"
            frame_path = str(Path(output_dir) / frame_filename)
            
            cmd = [
                "ffmpeg", "-y", "-i", video_path,
                "-ss", str(timestamp),  # Seek to specific timestamp
                "-vframes", "1",       # Extract just 1 frame
                "-vf", "scale=iw:-1", # Maintain aspect ratio
                frame_path
            ]
            
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=30
            )
            
            if result.returncode == 0 and Path(frame_path).exists():
                frame_paths.append(frame_path)
                logger.info(f"Extracted frame {i+1}/{num_frames} from video at {timestamp:.1f}s")
        
        return frame_paths
        
    except Exception as e:
        logger.error(f"Error extracting frames from video: {e}")
        return []

# ----------------------------- Data Processing Helpers ---------------------------------

def _parse_date_range_cell(cell: object) -> Tuple[str, str]:
    """
    Parse a date-range cell like:
      - '2024-09-02 - 2024-09-15'
      - '02/09/2024 – 15/09/2024' (en dash)
      - '2024-09-02 to 2024-09-15'
      - or two dates separated by space/dash variants.
    Returns DD/MM/YYYY for both.
    """
    if pd.isna(cell):
        raise ValueError("Date cell is empty or NaN")

    s = str(cell).strip()
    # Common separators: hyphen, en dash, 'to'
    parts = re.split(r"\s*[-–]\s*|\s+to\s+", s, flags=re.IGNORECASE)
    if len(parts) != 2:
        # Sometimes formats include extra text like '2024-09-02 - 2024-09-15 (PST)'
        # Try to grab the first two date-like tokens
        parts = re.findall(r"\d{1,4}[/\-]\d{1,2}[/\-]\d{2,4}", s)
        if len(parts) < 2:
            raise ValueError(f"Could not parse date range from: {s}")

    start_raw, end_raw = parts[0].strip(), parts[1].strip()
    start = pd.to_datetime(start_raw, dayfirst=False, errors="coerce")
    end = pd.to_datetime(end_raw.split()[0], dayfirst=False, errors="coerce")  # trim trailing words

    if pd.isna(start) or pd.isna(end):
        # Retry with dayfirst=True (e.g., DD/MM/YYYY)
        start = pd.to_datetime(start_raw, dayfirst=True, errors="coerce")
        end = pd.to_datetime(end_raw.split()[0], dayfirst=True, errors="coerce")

    if pd.isna(start) or pd.isna(end):
        raise ValueError(f"Unrecognized date formats in: {s}")

    return start.strftime("%d/%m/%Y"), end.strftime("%d/%m/%Y")

def extract_date_range(df: pd.DataFrame) -> Tuple[str, str]:
    """
    Scan the sheet (as DataFrame, headerless) to find time period information with various naming conventions
    and parse the adjacent cell as a date range.
    Returns (start_date, end_date) as DD/MM/YYYY.
    """
    # Define various time period naming conventions
    time_period_patterns = [
        "Reported Time Period:",
        "Time Period:",
        "Period:",
        "Date Range:",
        "Reporting Period:",
        "Report Period:",
        "Data Period:",
        "Coverage Period:",
        "Analysis Period:",
        "Time Frame:",
        "Date Range",
        "Time Period",
        "Reporting Period",
        "Report Period",
        "Data Period",
        "Coverage Period",
        "Analysis Period",
        "Time Frame"
    ]
    
    # First, try to find time period information in information boxes
    logger.info("Searching for time period information in information boxes...")
    for _, row in df.iterrows():
        first_col_value = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
        first_col_value = first_col_value.strip()
        
        # Check if any pattern matches
        for pattern in time_period_patterns:
            if pattern.lower() in first_col_value.lower():
                date_cell = row.iloc[1] if len(row) > 1 else None
                if pd.notna(date_cell):
                    try:
                        start_date, end_date = _parse_date_range_cell(date_cell)
                        logger.info("Extracted date range from information box (%s): %s to %s", pattern, start_date, end_date)
                        return start_date, end_date
                    except Exception as e:
                        logger.debug(f"Failed to parse date range from {pattern}: {e}")
                        continue

    # Alternative: look for TIME PERIOD column and extract dates from data
    logger.info("Looking for TIME PERIOD column in data...")
    for col_idx in range(len(df.columns)):
        col_name = str(df.iloc[0, col_idx]) if pd.notna(df.iloc[0, col_idx]) else ""
        if "TIME PERIOD" in col_name.upper():
            logger.info(f"Found TIME PERIOD column at index {col_idx}")
            # Get all non-null dates from this column
            dates = []
            for row_idx in range(1, len(df)):
                cell_value = df.iloc[row_idx, col_idx]
                if pd.notna(cell_value):
                    try:
                        if isinstance(cell_value, str):
                            date_obj = pd.to_datetime(cell_value)
                        else:
                            date_obj = cell_value
                        dates.append(date_obj)
                    except:
                        continue
            
            if dates:
                min_date = min(dates)
                max_date = max(dates)
                start_date = min_date.strftime("%d/%m/%Y")
                end_date = max_date.strftime("%d/%m/%Y")
                logger.info("Extracted date range from TIME PERIOD column: %s to %s", start_date, end_date)
                return start_date, end_date

    # Fallback: look for any date patterns in the data
    logger.warning("Could not find date range information, using fallback dates")
    return "01/01/2025", "31/12/2025"

def find_header_row(df: pd.DataFrame) -> int:
    """
    Heuristically locate the header row by matching expected header tokens.
    Falls back to row index 6 if not found.
    """
    expected = ['CREATIVE', 'PARENT', 'SUBSIDIARY', 'ADVERTISER', 'BRAND', 'PRODUCT']
    for i, row in df.iterrows():
        row_values = [str(v).strip() for v in row.values if pd.notna(v)]
        found = sum(1 for h in expected if h in row_values)
        if found >= 4:
            logger.info("Header row found at index %d (%d/expected matched)", i, found)
            return i
    logger.warning("Header row not found; falling back to row index 6")
    return 6

def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Normalize column names to snake_case, fill unnamed headers.
    """
    normalized = []
    for idx, col in enumerate(df.columns):
        if pd.isna(col) or str(col).strip() == "":
            normalized.append(f"unnamed_col_{idx}")
        else:
            normalized.append(str(col).strip().lower().replace(" ", "_"))
    df.columns = normalized
    return df

def extract_hyperlinks_from_excel(file_path: str,
                                  sheet_name: str = "Report",
                                  header_offset: int = 7) -> pd.DataFrame:
    """
    Extract a sheet as a DataFrame where each cell is either:
      - the manual hyperlink target (if a hyperlink is set), or
      - the URL inside an =HYPERLINK("url","text") formula, or
      - the cell's value when no hyperlink.
    Interprets the first row after `header_offset` as headers (if present).
    """
    wb = openpyxl.load_workbook(file_path, data_only=False, read_only=False)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Sheet '{sheet_name}' not found. Available: {wb.sheetnames}")
    ws = wb[sheet_name]

    data: List[List[object]] = []
    for row in ws.iter_rows(values_only=False):
        row_out: List[object] = []
        for cell in row:
            if cell.hyperlink and getattr(cell.hyperlink, "target", None):
                row_out.append(cell.hyperlink.target)
            else:
                val = cell.value
                if isinstance(val, str) and val.startswith("=HYPERLINK"):
                    m = re.match(r'=HYPERLINK\("([^"]+)",\s*"[^"]*"\)', val)
                    row_out.append(m.group(1) if m else val)
                else:
                    row_out.append(val)
        data.append(row_out)

    if header_offset > 0:
        data = data[header_offset:]

    link_df = pd.DataFrame(data)
    if not link_df.empty:
        link_df.columns = link_df.iloc[0]
        link_df = link_df.iloc[1:].reset_index(drop=True)

    return link_df

def load_main_data_frame(file_path: str,
                         sheet_name: str = "Report") -> pd.DataFrame:
    """
    Load the Excel sheet into a DataFrame WITHOUT trusting any header row,
    then detect header row and rebuild a proper DataFrame with headers.
    """
    # read with no header so we can detect it
    raw = pd.read_excel(file_path, sheet_name=sheet_name, header=None, dtype=object)
    header_idx = find_header_row(raw)

    headers = raw.iloc[header_idx].tolist()
    df = raw.iloc[header_idx + 1:].reset_index(drop=True)
    df.columns = headers
    df = normalize_columns(df)
    return df

def extract_context_sheet(file_path: str,
                          sheet_name: str = "Report") -> pd.DataFrame:
    """
    Load the sheet as-is (no header) for scanning context rows like 'Reported Time Period:'.
    First tries the Summary sheet, then falls back to the specified sheet.
    """
    # First try the Summary sheet which often contains metadata
    try:
        summary_df = pd.read_excel(file_path, sheet_name="Summary", header=None, dtype=object)
        # Check if Summary sheet has time period information
        for _, row in summary_df.iterrows():
            first_col_value = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            if "Reported Time Period:" in first_col_value:
                logger.info("Found time period information in Summary sheet")
                return summary_df
    except Exception as e:
        logger.debug(f"Could not read Summary sheet: {e}")
    
    # Fall back to the specified sheet
    return pd.read_excel(file_path, sheet_name=sheet_name, header=None, dtype=object)

def process_data(file_path: str,
                 sheet_name: str = "Report",
                 link_header_offset: int = 7,
                 link_column_name: str = "CREATIVE") -> pd.DataFrame:
    """
    Orchestrate: read sheet, extract date range, build main table with headers,
    attach 'link' column from hyperlink-extracted sheet (if available).
    """
    logger.info("Starting data processing for %s", file_path)

    # 1) Get a raw sheet for date scanning
    context_df = extract_context_sheet(file_path, sheet_name=sheet_name)
    start_date, end_date = extract_date_range(context_df)

    # 2) Build main data with detected header
    df = load_main_data_frame(file_path, sheet_name=sheet_name)

    # 3) Attach period columns
    df["period_start"] = start_date
    df["period_end"] = end_date

    # 4) Extract hyperlinks and add a 'link' column if possible
    try:
        link_df = extract_hyperlinks_from_excel(
            file_path=file_path,
            sheet_name=sheet_name,
            header_offset=link_header_offset
        )
        if not link_df.empty and link_column_name in link_df.columns:
            # Align lengths defensively
            link_series = link_df[link_column_name]
            link_series = link_series.reset_index(drop=True)
            df = df.reset_index(drop=True)
            n = min(len(df), len(link_series))
            df = df.iloc[:n].copy()
            df["link"] = link_series.iloc[:n].values
            logger.info("Added hyperlink column from '%s'", link_column_name)
        else:
            logger.warning("Hyperlink sheet missing or column '%s' not found; setting link=None", link_column_name)
            df["link"] = None
    except Exception as e:
        logger.warning("Hyperlink extraction failed (%s); continuing without links", e)
        df["link"] = None

    logger.info("Processing complete. Final shape: %s", df.shape)
    return df

def load_excel_data(file_path: str, limit: int = None) -> pd.DataFrame:
    """Load and normalise an Excel file using the local process_data pipeline."""
    try:
        logger.info(f"Loading Excel file: {file_path}")
        df = process_data(file_path, sheet_name="Report", link_header_offset=7, link_column_name="CREATIVE")
        logger.info(f"Loaded {len(df)} total rows from Excel file")

        if limit:
            df = df.head(limit)
            logger.info(f"Limited to first {len(df)} rows")

        logger.info(f"Available columns: {list(df.columns)}")
        return df

    except Exception as e:
        logger.error(f"Error loading Excel file: {e}")
        raise

# Global cache for creative name deduplication across all batches
_creative_cache = {}

def clear_global_cache():
    """Clear the global creative cache for fresh testing."""
    global _creative_cache
    _creative_cache.clear()
    logger.info("Global creative cache cleared")

def classify_is_ai_on_df(df: pd.DataFrame,
                         extractor: AIDetectionPipeline,
                         link_col: str = "link",
                         creative_col: str = "creative",
                         product_col: str = "product",
                         max_images: int = 3) -> pd.DataFrame:
    """
    Enhanced AI detection with OCR and LLM fallback.
    For each row:
      1) Quick keyword checks on text in creative/product (skip media if found).
      2) If no keywords, open creative page via Selenium, fetch media.
      3) Extract text from images/videos using OCR.
      4) Check if extracted text contains key AI terms (keyword matching).
      5) If no keyword matches, feed all extracted text to LLM for context-aware analysis.
      6) Classify; annotate reason in ai_source.
    """
    is_ai_flags: List[str] = []
    sources: List[str] = []
    
    # Use global cache for deduplication
    global _creative_cache

    for i in range(len(df)):
        creative_txt = str(df.at[i, creative_col]) if creative_col in df.columns and pd.notna(df.at[i, creative_col]) else ""
        product_txt = str(df.at[i, product_col]) if product_col in df.columns and pd.notna(df.at[i, product_col]) else ""
        link = str(df.at[i, link_col]) if link_col in df.columns and pd.notna(df.at[i, link_col]) else ""

        # 1) Quick checks - if keywords detected, skip media extraction
        if text_is_ai(creative_txt, product_txt):
            result = {'is_ai': 'Yes', 'source': 'keyword/brand in creative/product'}
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            # Cache the result for future deduplication
            cache_key = creative_txt
            _creative_cache[cache_key] = result
            logger.info(f"Row {i+1}: AI detected via keywords, skipping link access")
            continue

        # 2) If no link, mark as No
        if not link:
            is_ai_flags.append("No")
            sources.append("no link available")
            continue

        # 2.5) Check if we've already processed this unique creative name (global cache across batches)
        cache_key = creative_txt  # Use only creative name as cache key
        if cache_key in _creative_cache:
            # Use the cached result instead of accessing the link again
            cached = _creative_cache[cache_key]
            logger.info(f"Row {i+1}: Using cached result for creative '{creative_txt[:50]}...' (from previous occurrence)")
            is_ai_flags.append(cached['is_ai'])
            sources.append(cached['source'])
            continue

        logger.info(f"Processing row {i+1}/{len(df)}: Creative='{creative_txt[:50]}...', Product='{product_txt[:50]}...'")

        # 3) Load creative page + extract media ONLY if no keywords detected
        try:
            media = extractor.extract_media_from_creative_page(link)
        except Exception as e:
            result = {
                'is_ai': 'No',
                'source': f'media extraction error: {e}'
            }
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            _creative_cache[cache_key] = result
            continue

        # Check if media extraction returned None (shouldn't happen, but safety check)
        if media is None:
            result = {'is_ai': 'No', 'source': 'media extraction returned None'}
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            _creative_cache[cache_key] = result
            continue
        
        if not media.get("extraction_successful"):
            result = {'is_ai': 'No', 'source': 'no preview element at page'}
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            _creative_cache[cache_key] = result
            continue

        # Collect all extracted text for LLM analysis (if needed)
        all_extracted_text = []

        # 3a) Page preview text (sometimes includes labels/alt text)
        preview_text = media.get("preview_text", "")
        if preview_text:
            all_extracted_text.append(preview_text)
        
        # Check if preview text contains key AI terms
        if text_is_ai(preview_text, product_txt):
            result = {'is_ai': 'Yes', 'source': 'page preview text (keyword match)'}
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            _creative_cache[cache_key] = result
            continue

        # 3b) Try images first (often creatives are stills)
        image_urls = media.get("image_urls", []) or []
        found_ai_keyword = False
        reason = ""
        dl_count = 0
        image_texts = []

        for url in image_urls:
            if dl_count >= max_images:
                break
            fname = f"img_{i}_{dl_count}.jpg"
            fpath = extractor.download_media_from_url(url, filename=fname)
            if not fpath:
                dl_count += 1
                continue
            text = ocr_image(fpath)
            if text:
                image_texts.append(text)
                all_extracted_text.append(text)
            
            # Check if extracted text contains key AI terms
            if text_is_ai(text, product_txt):
                found_ai_keyword = True
                reason = "image OCR (keyword match)"
                break
            dl_count += 1

        if found_ai_keyword:
            result = {'is_ai': 'Yes', 'source': reason}
            is_ai_flags.append(result['is_ai'])
            sources.append(result['source'])
            _creative_cache[cache_key] = result
            # Clean up downloaded image files after processing
            for idx in range(dl_count + 1):
                try:
                    fname = f"img_{i}_{idx}.jpg"
                    fpath = Path("temporary_media") / fname
                    if fpath.exists():
                        fpath.unlink()
                        logger.debug(f"Cleaned up image file: {fname}")
                except Exception as e:
                    logger.warning(f"Could not delete image file {fname}: {e}")
            continue

        # 3c) If no image keyword hit, try first video (frame extraction + OCR) if possible
        video_urls = media.get("video_urls", []) or []
        video_found_ai_keyword = False
        video_texts = []
        
        if video_urls and OCR_AVAILABLE and has_ffmpeg():
            first_video = video_urls[0]
            vname = f"vid_{i}.mp4"
            vpath = extractor.download_media_from_url(first_video, filename=vname)
            if vpath:
                with tempfile.TemporaryDirectory() as td:
                    # Extract 3 frames evenly spaced throughout the video
                    frame_paths = extract_frames_from_video(vpath, td, num_frames=3)
                    
                    # Run OCR on each frame
                    for frame_path in frame_paths:
                        frame_text = ocr_image(frame_path)
                        if frame_text:
                            video_texts.append(frame_text)
                            all_extracted_text.append(frame_text)
                        
                        # Check if extracted text contains key AI terms
                        if text_is_ai(frame_text, product_txt):
                            result = {'is_ai': 'Yes', 'source': 'video frame OCR (keyword match)'}
                            is_ai_flags.append(result['is_ai'])
                            sources.append(result['source'])
                            _creative_cache[cache_key] = result
                            video_found_ai_keyword = True
                            break
                    
                    # Clean up the downloaded video file
                    try:
                        if Path(vpath).exists():
                            Path(vpath).unlink()
                            logger.debug(f"Cleaned up video file: {vpath}")
                    except Exception as e:
                        logger.warning(f"Could not delete video file {vpath}: {e}")
                
                # If we found AI via keywords, continue to next row
                if video_found_ai_keyword:
                            continue

        # 3d) If no keyword matches found, use LLM to analyze all extracted text
        # Combine all extracted text: preview, images, videos, plus original creative/product text
        combined_text = " ".join([
            creative_txt,
            product_txt,
            *all_extracted_text
        ]).strip()
        
        if combined_text and extractor.openai_client:
            logger.info(f"Row {i+1}: No keyword matches found, using LLM to analyze extracted text...")
            try:
                is_ai_llm = extractor.detect_ai_content_with_openai(combined_text)
                if is_ai_llm:
                    # Determine source based on what text was analyzed
                    source_parts = []
                    if preview_text:
                        source_parts.append("preview")
                    if image_texts:
                        source_parts.append("image OCR")
                    if video_texts:
                        source_parts.append("video frame OCR")
                    if creative_txt or product_txt:
                        source_parts.append("creative/product text")
                    
                    source = f"LLM analysis ({', '.join(source_parts)})"
                    result = {'is_ai': 'Yes', 'source': source}
                    is_ai_flags.append(result['is_ai'])
                    sources.append(result['source'])
                    _creative_cache[cache_key] = result
                    
                    # Clean up any remaining downloaded files
                    for idx in range(dl_count):
                        try:
                            fname = f"img_{i}_{idx}.jpg"
                            fpath = Path("temporary_media") / fname
                            if fpath.exists():
                                fpath.unlink()
                        except Exception:
                            pass
                    continue
                else:
                    logger.info(f"Row {i+1}: LLM determined content is not AI-related")
            except Exception as e:
                logger.warning(f"Row {i+1}: LLM analysis failed: {e}, marking as No")
        elif combined_text and not extractor.openai_client:
            logger.debug(f"Row {i+1}: OpenAI client not available, skipping LLM analysis")

        # If we got here—no AI evidence found (neither keywords nor LLM)
        result = {'is_ai': 'No', 'source': 'no ai signals found (keyword or LLM)'}
        is_ai_flags.append(result['is_ai'])
        sources.append(result['source'])
        _creative_cache[cache_key] = result
        
        # Clean up any remaining downloaded files
        for idx in range(dl_count):
            try:
                fname = f"img_{i}_{idx}.jpg"
                fpath = Path("temporary_media") / fname
                if fpath.exists():
                    fpath.unlink()
            except Exception:
                pass

    out = df.copy()
    out["Is AI"] = is_ai_flags
    out["ai_source"] = sources
    return out

def run_pipeline(df: pd.DataFrame,
                 config_file: str = "config.json",
                 link_col: str = "link",
                 creative_col: str = "creative",
                 product_col: str = "product") -> pd.DataFrame:
    """
    Enhanced pipeline with lazy login and comprehensive AI detection.
    """
    # Only init/login if any rows need deeper inspection
    logger.info(f"Checking {len(df)} rows for quick keyword matches...")
    needs_web = []
    for i in range(len(df)):
        creative_txt = str(df.at[i, creative_col]) if creative_col in df.columns and pd.notna(df.at[i, creative_col]) else ""
        product_txt  = str(df.at[i, product_col]) if product_col in df.columns and pd.notna(df.at[i, product_col]) else ""
        if not text_is_ai(creative_txt, product_txt):
            needs_web.append(i)
    
    logger.info(f"Quick keyword check: {len(needs_web)} rows need web access, {len(df) - len(needs_web)} rows matched keywords")
    
    if not needs_web:
        # Everyone was a quick hit
        logger.info("All rows matched keywords - skipping web access")
        classified = df.copy()
        classified["Is AI"] = ["Yes"] * len(df)
        classified["ai_source"] = ["keyword/brand in creative/product"] * len(df)
        return classified

    # Spin up the extractor just once
    extractor = AIDetectionPipeline(config_file=config_file)
    if not extractor.initialize_vivvix():
        # If login fails, still return something deterministic
        classified = df.copy()
        classified["Is AI"] = [
            "Yes" if text_is_ai(
                str(classified.at[i, creative_col]) if creative_col in df.columns and pd.notna(classified.at[i, creative_col]) else "",
                str(classified.at[i, product_col]) if product_col in df.columns and pd.notna(classified.at[i, product_col]) else ""
            ) else "No"
            for i in range(len(classified))
        ]
        classified["ai_source"] = [
            "keyword/brand in creative/product" if v == "Yes" else "login failed; quick checks only"
            for v in classified["Is AI"]
        ]
        return classified

    try:
        logger.info(f"Starting classification for {len(df)} rows that need web access")
        result = classify_is_ai_on_df(
            df=df,
            extractor=extractor,
            link_col=link_col,
            creative_col=creative_col,
            product_col=product_col,
            max_images=3
        )
        logger.info(f"Classification complete. Processed {len(result)} rows")
    except Exception as e:
        logger.error(f"Error during classification: {e}", exc_info=True)
        # Return partial results or fallback
        classified = df.copy()
        classified["Is AI"] = [
            "Yes" if text_is_ai(
                str(classified.at[i, creative_col]) if creative_col in df.columns and pd.notna(classified.at[i, creative_col]) else "",
                str(classified.at[i, product_col]) if product_col in df.columns and pd.notna(classified.at[i, product_col]) else ""
            ) else "No"
            for i in range(len(classified))
        ]
        classified["ai_source"] = [
            "keyword/brand in creative/product" if v == "Yes" else f"classification error: {str(e)}"
            for v in classified["Is AI"]
        ]
        result = classified
    finally:
        try:
            extractor.close_browser()
        except Exception as e:
            logger.warning(f"Error closing browser: {e}")

    return result

def main():
    """Main function to run the AI detection pipeline."""
    try:
        # Load the specific Excel file
        file_path = "data/Meta_Competitive_AI_Data_1595558.xlsx"
        df = load_excel_data(file_path, limit=50)  # First 50 rows for testing
        
        # Display sample of the data
        print(f"\n=== Sample Data (First 5 Rows) ===")
        print(df.head().to_string())
        
        # Check available capabilities
        print(f"\n=== System Capabilities ===")
        print(f"OCR Available: {OCR_AVAILABLE}")
        print(f"FFmpeg Available: {has_ffmpeg()}")
        print(f"Selenium Available: {SELENIUM_AVAILABLE}")
        print(f"OpenAI Available: {OPENAI_AVAILABLE}")
        
        # Detect AI content using enhanced pipeline
        logger.info("Starting enhanced AI detection...")
        df_with_ai = run_pipeline(df, config_file="config.json")
        
        # Save results
        output_file = "processed_data/ai_detection_consolidated_results.csv"
        df_with_ai.to_csv(output_file, index=False)
        logger.info(f"Results saved to {output_file}")
        
        # Print summary
        ai_count = df_with_ai['Is AI'].value_counts()
        print(f"\n=== AI Detection Results ===")
        print(f"Total rows processed: {len(df_with_ai)}")
        print(f"AI-related creatives: {ai_count.get('Yes', 0)}")
        print(f"Non-AI creatives: {ai_count.get('No', 0)}")
        
        # Show detection sources
        source_count = df_with_ai['ai_source'].value_counts()
        print(f"\n=== Detection Sources ===")
        for source, count in source_count.items():
            print(f"  {source}: {count}")
        
        # Show some examples
        print(f"\n=== Sample Results ===")
        ai_creatives = df_with_ai[df_with_ai['Is AI'] == 'Yes']
        if not ai_creatives.empty:
            print("AI-related creatives:")
            for i, row in ai_creatives.head(5).iterrows():
                creative_text = str(row.get('creative', '')) if pd.notna(row.get('creative')) else 'N/A'
                product_text = str(row.get('product', '')) if pd.notna(row.get('product')) else 'N/A'
                source = row.get('ai_source', 'Unknown')
                print(f"  Row {i+1}: Creative='{creative_text[:80]}...', Product='{product_text[:50]}...', Source='{source}'")
        else:
            print("No AI-related creatives found in the first 50 rows")
        
        # Show some non-AI examples
        non_ai_creatives = df_with_ai[df_with_ai['Is AI'] == 'No']
        if not non_ai_creatives.empty:
            print(f"\nNon-AI creatives (sample):")
            for i, row in non_ai_creatives.head(3).iterrows():
                creative_text = str(row.get('creative', '')) if pd.notna(row.get('creative')) else 'N/A'
                product_text = str(row.get('product', '')) if pd.notna(row.get('product')) else 'N/A'
                source = row.get('ai_source', 'Unknown')
                print(f"  Row {i+1}: Creative='{creative_text[:80]}...', Product='{product_text[:50]}...', Source='{source}'")
        
    except Exception as e:
        logger.error(f"Error in main function: {e}")
        raise

if __name__ == "__main__":
    main()
