#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Browser Worker - Single Selenium session manager
Handles browser initialization, login, and cookie extraction.
This module does NOT import Streamlit.
"""

import os
import re
import sys
import time
import logging
import queue
import subprocess
import threading
from dataclasses import dataclass
from typing import Dict, Optional, Any
from pathlib import Path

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

# Undetected ChromeDriver
try:
    import undetected_chromedriver as uc
    UNDETECTED_CHROME_AVAILABLE = True
except Exception:
    UNDETECTED_CHROME_AVAILABLE = False

logger = logging.getLogger(__name__)

# Regex to extract "Current browser version is 145.0.7632.117" -> 145
CHROME_VERSION_FROM_ERROR_RE = re.compile(
    r"Current browser version is (\d+)(?:\.\d+)*", re.IGNORECASE
)


def _get_chrome_version_main() -> Optional[int]:
    """Detect installed Chrome major version on Windows, macOS, or Linux. Returns None if unknown."""
    try:
        if os.name == "nt":
            # Windows: try chrome.exe --version from common paths
            for exe in [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            ]:
                if exe and os.path.exists(exe):
                    out = subprocess.check_output(
                        [exe, "--version"],
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=5,
                    ).decode("utf-8", errors="ignore")
                    # e.g. "Google Chrome 145.0.7632.117"
                    m = re.search(r"Chrome\s+(\d+)", out, re.IGNORECASE)
                    if m:
                        return int(m.group(1))
                    break
        elif sys.platform == "darwin":
            # macOS
            chrome_path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            if os.path.exists(chrome_path):
                out = subprocess.check_output(
                    [chrome_path, "--version"],
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                ).decode("utf-8", errors="ignore")
                m = re.search(r"Chrome\s+(\d+)", out, re.IGNORECASE)
                if m:
                    return int(m.group(1))
        else:
            # Linux
            out = subprocess.check_output(
                ["google-chrome", "--version"],
                stderr=subprocess.STDOUT,
                timeout=5,
            ).decode("utf-8", errors="ignore")
            parts = out.split()
            if len(parts) >= 2:
                # "Google Chrome 145.0.7632.117" or "Chromium 145.0.7632.117"
                ver = parts[2].split(".")[0]
                return int(ver)
    except Exception as e:
        logger.debug(f"Could not detect Chrome version: {e}")
    return None


@dataclass
class BrowserAuth:
    """Authentication data extracted from browser session."""
    cookies: Dict[str, str]
    headers: Dict[str, str]
    session_id: Optional[str] = None
    access_key: Optional[str] = None


class BrowserWorker:
    """
    Single Chrome session — handles browser setup, Vivvix login, and media URL extraction.
    Multiple instances are managed concurrently by BrowserPool.
    """
    def __init__(self, config_file: str = "permissions/config.json"):
        """
        Initialize browser worker.
        
        Args:
            config_file: Path to configuration file with credentials
        """
        self.config_file = config_file
        self.config = self._load_config()
        self.driver: Optional[Any] = None
        self._auth: Optional[BrowserAuth] = None
        self._initialized = False
        self._lock = threading.Lock()
        self._user_data_dir = None  # Store for cleanup
        self._virtual_display = None  # Xvfb virtual display (Linux/Docker)
        
        # Vivvix URLs
        self.auth_url = "https://auth.vivvix.com/login?client_id=4l7i1ck2nr7ni653nfln2v576a&redirect_uri=https%3A%2F%2Fapp.vivvix.com%2F360%2FKMI%2FIntelliDrive%2FApplUI%2FSecurity%2FLoginFromOIDC.aspx&response_type=code&scope=openid%20profile%20email%20aws.cognito.signin.user.admin&code_challenge=iiIlv70dFHcdOOA9CJFL26IlBq1ItxkOuj43u7mWfHI&code_challenge_method=S256&state=OpenIdConnect.AuthenticationProperties%3DwyeIRxJ8HUrg75KUCL7EoMuPVxh63tzsUqfiNFhH6iObU8he-ZK-EHDhhZzZBto0bllTvIpmbScRTr6-10k79opUQT31K_CwDBhAqVCpqrnl3OimkeBS1vDps6MbPQkbKveiOahg3bOSeLTgFKroWxC3jA6D09kYi4qVt1494GfM2yLG-qWwSBJpFaF-PQdNUr3AVvefZyHXdBhINJ3esSsldUqQLH0jWjMofvJUwIqQnIiqeV17xCs9rxjsZz2w2ImvJGQNKqd0rY7uClH1KUYcBP_bT5xxEw355C4XfUspUpUmz3RsPhUy8GoU3a-B44lJOGRSRnm9iND0m7ehv3BaHPaf2lNfOe9AJygUk7zqABpTza7Oyo3P-iTXefU7qwxgy73D7ovumgG2ACX4Y30MeotI-2SxCKg-ZUHaON-HoOdIa9S8_eTIhWIb6v2xJNSGyBF7LRI5FPfQcdo1WPoBIqilTTkIbgA-aU5gvzIxx2zZd99af9ynKfeKCgH-IR_uVwv955dM8l--1HSs8rol3Nx2iCWYk89-Ibzspi_aWoU_Ip0-UKSrvRboXgDrW6KHmzmU1DWyZU3FtxFDrDQ4-9ZS5tfnkhhEjgIZP0ymaPXWV_G-hhky6sNuR67XIhuQL5PzbnwmhIA6uZakm7eBA7t_8KR7ZmIJJEMMU0HVw3rB-Nx9-5Fq_lseHDeT2Ma7l0YTvmVOt6ljH8LtG6UVRa1tA_rKUbBFrGMe-lY&response_mode=form_post&nonce=638908493989376354.MDg4NGUzMTItNzQ3OS00YjM5LWEwNGYtM2MzMjkxNjMzZmExMmYzOWY3MDYtZTY4Yi00ZDQ5LTlmZGEtZWJlMTBiNjUxODg3&x-client-SKU=ID_NET461&x-client-ver=5.3.0.0"
        self.base_url = "https://app.vivvix.com/360/KMI/IntelliDrive/ApplUI/Spas/Creatives/CreativesViewerPage.aspx?.pl=CreativeViewer&.noReturnTo=1#/CreativesViewer"
    
    def _load_config(self) -> Dict:
        """Load configuration from JSON file."""
        import json
        
        possible_paths = [
            self.config_file,
            os.path.join(os.getcwd(), self.config_file),
            os.path.abspath(self.config_file),
            os.path.join("/app", self.config_file),
            os.path.join("/app", "permissions", "config.json"),
            os.path.join(os.getcwd(), "permissions", "config.json"),
        ]
        
        for path in possible_paths:
            try:
                if os.path.exists(path):
                    with open(path, 'r') as f:
                        config = json.load(f)
                    logger.info(f"Config loaded from: {path}")
                    return config
            except Exception as e:
                logger.debug(f"Failed to load config from {path}: {e}")
                continue
        
        logger.error(f"Failed to load config from any path: {possible_paths}")
        return {}
    
    def _try_start_virtual_display(self) -> bool:
        """
        Start an Xvfb virtual display via pyvirtualdisplay (Linux only).

        Running Chrome against a virtual display rather than in --headless mode
        makes it indistinguishable from a normal headed browser, bypassing most
        bot-detection fingerprinting on Vivvix and its AWS Cognito login page.

        Returns True if a virtual display was started successfully.
        """
        try:
            from pyvirtualdisplay import Display  # type: ignore[import]
            display = Display(visible=False, size=(1920, 1080))
            display.start()
            self._virtual_display = display
            logger.info(
                "Xvfb virtual display started (DISPLAY=%s) — Chrome will run "
                "non-headless for maximum bot-detection bypass",
                os.getenv("DISPLAY"),
            )
            return True
        except ImportError:
            logger.debug(
                "pyvirtualdisplay not installed — install it with: "
                "pip install pyvirtualdisplay"
            )
        except Exception as exc:
            logger.warning("Could not start Xvfb virtual display: %s", exc)
        return False

    def _setup_remote_browser(self) -> bool:
        """
        Connect to a remote Selenium Grid node (e.g. selenium/standalone-chrome
        running in a separate Docker container).

        Activated when the SELENIUM_REMOTE_URL environment variable is set.
        Example: SELENIUM_REMOTE_URL=http://selenium:4444

        Note: undetected_chromedriver is a local-only tool and cannot be used
        with remote WebDriver, so this path uses standard Selenium with CDP
        stealth patches applied instead.
        """
        if not SELENIUM_AVAILABLE:
            logger.warning("Selenium not available — cannot connect remotely")
            return False

        remote_url = os.getenv("SELENIUM_REMOTE_URL", "").rstrip("/")
        if not remote_url:
            return False

        # Normalise: accept bare host:port as well as full /wd/hub URL
        if not remote_url.endswith("/wd/hub"):
            remote_url = f"{remote_url}/wd/hub"

        logger.info("Remote Selenium URL: %s", remote_url)

        try:
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options

            options = Options()
            # ------------------------------------------------------------------
            # Do NOT pass --headless here.
            #
            # selenium/standalone-chrome internally runs Xvfb (X Virtual
            # Framebuffer) and starts Chrome against that virtual display in
            # fully "headed" mode.  Passing --headless would throw away the
            # virtual display and expose all the headless Chrome fingerprints
            # that Vivvix's bot-detection systems look for.
            # ------------------------------------------------------------------
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--window-size=1920,1080")
            # Speed
            options.add_argument("--disable-extensions")
            options.add_argument("--disable-plugins")
            options.add_argument("--blink-settings=imagesEnabled=false")
            options.add_argument("--disable-background-networking")
            options.add_argument("--disable-background-timer-throttling")
            options.add_argument("--disable-renderer-backgrounding")
            options.add_argument("--disable-features=TranslateUI,BlinkGenPropertyTrees")
            options.add_argument("--disable-infobars")
            options.add_argument("--disable-notifications")
            # Stealth — suppress automation signals
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option("useAutomationExtension", False)

            self.driver = webdriver.Remote(
                command_executor=remote_url,
                options=options,
            )

            # CDP stealth patches — mask navigator.webdriver and other signals.
            # These run before any page script, matching what undetected_chromedriver does.
            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": """
                        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                        window.chrome = {
                            runtime: {},
                            loadTimes: function() {},
                            csi: function() {},
                            app: {},
                        };
                        Object.defineProperty(navigator, 'plugins', {
                            get: () => [1, 2, 3, 4, 5],
                        });
                        Object.defineProperty(navigator, 'languages', {
                            get: () => ['en-US', 'en'],
                        });
                        const _origQuery = window.navigator.permissions.query;
                        window.navigator.permissions.query = (params) =>
                            params.name === 'notifications'
                                ? Promise.resolve({ state: Notification.permission })
                                : _origQuery(params);
                    """
                },
            )

            self.driver.set_page_load_timeout(30)
            self.driver.implicitly_wait(5)
            logger.info("Remote Chrome connected: %s", remote_url)
            return True

        except Exception as exc:
            logger.error("Remote browser setup failed: %s", exc)
            return False

    def _setup_browser(self) -> bool:
        """
        Set up the Chrome browser.

        Priority order:
          1. Remote Selenium Grid (SELENIUM_REMOTE_URL env var is set)
          2. undetected-chromedriver (local, preferred for bot-detection bypass)
          3. Standard Selenium Chrome (local fallback)
        """
        # --- Remote path (Docker Compose / Selenium Grid) ---
        if os.getenv("SELENIUM_REMOTE_URL"):
            return self._setup_remote_browser()

        if not SELENIUM_AVAILABLE:
            logger.warning("Selenium not available")
            return False

        try:
            if UNDETECTED_CHROME_AVAILABLE:
                logger.info("Using undetected-chromedriver")
                options = uc.ChromeOptions()

                # ------------------------------------------------------------------
                # Display / headless strategy
                #
                # Priority:
                #   1. Xvfb virtual display (Linux/Docker) — Chrome runs "headed"
                #      against the virtual screen.  Vivvix cannot distinguish this
                #      from a real browser. Best bot-detection bypass.
                #   2. Real X display (local dev on Linux/macOS with a desktop) —
                #      Chrome runs headed normally.  No headless flag needed.
                #   3. --headless=new fallback — only used when neither a virtual
                #      nor a real display is available (e.g. SSH without X, CI).
                #      WARNING: some sites including Vivvix's login page detect
                #      headless mode and block the session.
                # ------------------------------------------------------------------
                in_docker = os.path.exists("/.dockerenv")
                has_real_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))

                if in_docker and not has_real_display:
                    # Container without a display — try to start Xvfb
                    virtual_ok = self._try_start_virtual_display()
                    is_headless = not virtual_ok
                    if is_headless:
                        logger.warning(
                            "No virtual display available and running in Docker. "
                            "Falling back to --headless=new. "
                            "Install pyvirtualdisplay + xvfb to avoid bot-detection."
                        )
                else:
                    # Local dev or container that already has a display (e.g. CI
                    # with Xvfb already started externally).
                    is_headless = os.getenv("HEADLESS", "false").lower() == "true"

                # Performance optimizations for faster startup
                if is_headless:
                    options.add_argument("--headless=new")
                    options.add_argument("--no-sandbox")
                    options.add_argument("--disable-dev-shm-usage")
                    options.add_argument("--disable-gpu")
                    options.add_argument("--single-process")
                    options.add_argument("--disable-software-rasterizer")
                else:
                    options.add_argument("--disable-dev-shm-usage")
                
                # Speed optimizations
                options.add_argument("--disable-extensions")
                options.add_argument("--disable-plugins")
                options.add_argument("--blink-settings=imagesEnabled=false")  # Don't load images for faster page loads
                options.add_argument("--window-size=1920,1080")
                options.add_argument("--disable-infobars")
                options.add_argument("--disable-notifications")
                options.add_argument("--disable-background-networking")
                options.add_argument("--disable-background-timer-throttling")
                options.add_argument("--disable-renderer-backgrounding")
                options.add_argument("--disable-backgrounding-occluded-windows")
                options.add_argument("--disable-features=TranslateUI,BlinkGenPropertyTrees")
                
                # Clear cache before each run - use fresh user data directory
                # This prevents cached login sessions from interfering
                import tempfile
                import shutil
                
                # Clear existing cache directory if it exists
                cache_dir = Path("browser_cache/chrome_user_data")
                if cache_dir.exists():
                    try:
                        shutil.rmtree(cache_dir)
                        logger.info("Cleared existing browser cache directory")
                    except Exception as e:
                        logger.warning(f"Could not clear cache directory: {e}")
                
                # Use temporary user data directory (cleared each time)
                user_data_dir = Path(tempfile.mkdtemp(prefix="chrome_user_data_"))
                self._user_data_dir = user_data_dir  # Store for cleanup
                options.add_argument(f"--user-data-dir={user_data_dir.absolute()}")
                logger.debug(f"Using temporary user data directory: {user_data_dir}")
                
                chrome_driver_path = None
                if os.path.exists("/usr/local/bin/chromedriver"):
                    chrome_driver_path = "/usr/local/bin/chromedriver"

                version_main = _get_chrome_version_main()
                if version_main is not None:
                    logger.info(f"Detected Chrome major version: {version_main}")

                driver_kw = dict(
                    options=options,
                    version_main=version_main,
                    driver_executable_path=chrome_driver_path or self.config.get("chrome_driver_path") or None,
                    headless=is_headless,
                    use_subprocess=False,
                )
                # Remove None driver_executable_path so uc uses its default
                if driver_kw["driver_executable_path"] is None:
                    del driver_kw["driver_executable_path"]

                try:
                    self.driver = uc.Chrome(**driver_kw)
                except Exception as e:
                    err_str = str(e)
                    # Retry with version from error: "Current browser version is 145.0.7632.117"
                    match = CHROME_VERSION_FROM_ERROR_RE.search(err_str)
                    if match:
                        version_from_error = int(match.group(1))
                        logger.warning(
                            f"ChromeDriver version mismatch. Retrying with version_main={version_from_error} (from error message)."
                        )
                        driver_kw["version_main"] = version_from_error
                        if "driver_executable_path" not in driver_kw and (chrome_driver_path or self.config.get("chrome_driver_path")):
                            driver_kw["driver_executable_path"] = chrome_driver_path or self.config.get("chrome_driver_path")
                        self.driver = uc.Chrome(**driver_kw)
                    else:
                        raise

                logger.info("Undetected-chromedriver initialized")
            else:
                # Fallback to standard Selenium
                logger.warning("Falling back to standard Selenium")
                chrome_options = Options()

                in_docker = os.path.exists("/.dockerenv")
                has_real_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
                if in_docker and not has_real_display:
                    # Virtual display may already have been started above; if not, try again
                    if not self._virtual_display:
                        self._try_start_virtual_display()
                    is_headless = self._virtual_display is None
                else:
                    is_headless = os.getenv("HEADLESS", "false").lower() == "true"

                if is_headless:
                    chrome_options.add_argument("--headless=new")
                
                chrome_options.add_argument("--no-sandbox")
                chrome_options.add_argument("--disable-dev-shm-usage")
                chrome_options.add_argument("--disable-blink-features=AutomationControlled")
                chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
                chrome_options.add_experimental_option('useAutomationExtension', False)
                
                if self.config.get("chrome_driver_path"):
                    self.driver = webdriver.Chrome(
                        service=Service(self.config["chrome_driver_path"]),
                        options=chrome_options
                    )
                else:
                    self.driver = webdriver.Chrome(options=chrome_options)
                
                self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
                    'source': '''
                        Object.defineProperty(navigator, 'webdriver', {
                            get: () => undefined
                        });
                    '''
                })
            
            # Reduced timeouts for faster failure detection
            self.driver.set_page_load_timeout(30)  # Reduced from 60
            self.driver.implicitly_wait(5)  # Reduced from 10 - faster element lookup
            return True
            
        except Exception as e:
            logger.error(f"Browser setup failed: {e}")
            return False
    
    def _find_login_element(self, element_type: str):
        """Find login form elements."""
        selectors = {
            "username": ["#signInFormUsername", "//input[@name='username']", "//input[@type='text']"],
            "password": ["#signInFormPassword", "//input[@type='password']"],
            "button": ["//input[@name='signInSubmitButton']", "//input[@type='submit']", "//button[@type='submit']"]
        }
        
        for selector in selectors.get(element_type, []):
            try:
                if selector.startswith("#"):
                    element = self.driver.find_element(By.CSS_SELECTOR, selector)
                else:
                    element = self.driver.find_element(By.XPATH, selector)
                return element
            except NoSuchElementException:
                continue
        return None
    
    def initialize_and_login(self) -> BrowserAuth:
        """
        Initialize browser and perform login.
        Returns BrowserAuth with cookies and headers.
        """
        with self._lock:
            if self._initialized and self._auth:
                return self._auth
            
            if not self._setup_browser():
                raise RuntimeError("Failed to setup browser")
            
            username = self.config.get("username", "")
            password = self.config.get("password", "")
            
            if not username or not password:
                raise ValueError("Vivvix credentials not found in config")
            
            logger.info("Navigating to auth page...")
            self.driver.get(self.auth_url)
            
            try:
                WebDriverWait(self.driver, 15).until(  # Reduced from 20
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
            except TimeoutException:
                pass
            
            # Wait for login form to be visible - try multiple approaches
            username_field = None
            password_field = None
            login_button = None
            
            # Try waiting for form elements with increasing timeouts
            for attempt in range(3):
                time.sleep(2 + attempt)  # Wait 2s, 3s, 4s
                
                # Try to find elements using different methods
                username_field = self._find_login_element("username")
                password_field = self._find_login_element("password")
                login_button = self._find_login_element("button")
                
                if all([username_field, password_field, login_button]):
                    logger.info(f"Login form found after {attempt + 1} attempts")
                    break
                else:
                    logger.debug(f"Login form not complete, attempt {attempt + 1}/3")
                    # Try scrolling to make sure form is visible
                    try:
                        self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight/2);")
                    except:
                        pass
            
            # Final check with explicit wait
            if not all([username_field, password_field, login_button]):
                try:
                    # Try waiting for any of the username field selectors
                    WebDriverWait(self.driver, 5).until(
                        EC.any_of(
                            EC.presence_of_element_located((By.CSS_SELECTOR, "#signInFormUsername")),
                            EC.presence_of_element_located((By.XPATH, "//input[@name='username']")),
                            EC.presence_of_element_located((By.XPATH, "//input[@type='text']"))
                        )
                    )
                    time.sleep(2)
                    username_field = self._find_login_element("username")
                    password_field = self._find_login_element("password")
                    login_button = self._find_login_element("button")
                except TimeoutException:
                    pass
            
            if not all([username_field, password_field, login_button]):
                # Log page source snippet for debugging
                try:
                    page_snippet = self.driver.page_source[:500] if self.driver else "No driver"
                    logger.error(f"Login form elements not found. Page snippet: {page_snippet}")
                except:
                    pass
                raise RuntimeError("Login form elements not found")
            
            logger.info("Filling login form...")
            self.driver.execute_script("arguments[0].value = arguments[1];", username_field, username)
            self.driver.execute_script("arguments[0].value = arguments[1];", password_field, password)
            time.sleep(0.5)  # Reduced from 1
            
            self.driver.execute_script("arguments[0].click();", login_button)
            
            try:
                WebDriverWait(self.driver, 20).until(  # Reduced from 30
                    lambda d: 'app.vivvix.com' in d.current_url and 'login' not in d.current_url.lower()
                )
                logger.info("Login successful")
            except TimeoutException:
                raise RuntimeError("Login timeout - could not confirm successful login")
            
            # Extract cookies
            cookies = {}
            for cookie in self.driver.get_cookies():
                cookies[cookie['name']] = cookie['value']
            
            # Extract headers
            headers = {
                'User-Agent': self.driver.execute_script("return navigator.userAgent;"),
            }
            
            # Try to extract access key from page source or cookies
            access_key = None
            try:
                page_source = self.driver.page_source
                # Look for accessKey in page source
                import re
                access_key_match = re.search(r'accessKey["\']?\s*[:=]\s*["\']([^"\']+)', page_source)
                if access_key_match:
                    access_key = access_key_match.group(1)
            except Exception:
                pass
            
            self._auth = BrowserAuth(
                cookies=cookies,
                headers=headers,
                access_key=access_key
            )
            self._initialized = True
            
            return self._auth
    
    def extract_media_urls(self, creative_url: str) -> Dict[str, Any]:
        """
        Navigate to creative page and extract media URLs.
        Returns dict with video_urls, image_urls, preview_text, preview_html.
        Thread-safe: uses lock to prevent concurrent browser access.
        """
        if not self.driver:
            raise RuntimeError("Browser not initialized")
        
        # Use lock to ensure only one thread accesses browser at a time
        with self._lock:
            try:
                logger.info(f"Extracting media from: {creative_url}")
                
                # Navigate to the creative page
                self.driver.get(creative_url)
                
                # Wait for initial page load
                try:
                    WebDriverWait(self.driver, 20).until(
                        lambda d: d.execute_script("return document.readyState") == "complete"
                    )
                    logger.debug("Page readyState is complete")
                except TimeoutException:
                    logger.warning("Page readyState timeout, continuing anyway")
                
                # Check if we got redirected to login (session expired)
                current_url = self.driver.current_url
                if 'login' in current_url.lower():
                    logger.warning(f"Redirected to login page: {current_url}")
                    # Try to refresh auth and navigate again
                    self.refresh_auth()
                    time.sleep(2)
                    self.driver.get(creative_url)
                    try:
                        WebDriverWait(self.driver, 20).until(
                            lambda d: d.execute_script("return document.readyState") == "complete"
                        )
                    except TimeoutException:
                        pass
                
                # Wait for jQuery/AJAX to finish (if present)
                try:
                    WebDriverWait(self.driver, 10).until(
                        lambda d: d.execute_script("return typeof jQuery === 'undefined' or jQuery.active == 0")
                    )
                    logger.debug("jQuery/AJAX finished")
                except (TimeoutException, Exception):
                    logger.debug("jQuery check timeout or not present")
                
                # Wait longer for dynamic content to load
                time.sleep(5)  # Increased from 3 to 5 seconds
                
                # Try to wait for creative content to load - look for specific indicators
                try:
                    # Wait for creative viewer or media elements
                    WebDriverWait(self.driver, 10).until(
                        lambda d: (
                            len(d.find_elements(By.TAG_NAME, "img")) > 0 or 
                            len(d.find_elements(By.TAG_NAME, "video")) > 0 or
                            len(d.find_elements(By.TAG_NAME, "iframe")) > 0 or
                            "CreativeViewer" in d.page_source or
                            "CreativeThumbnailViewer" in d.page_source or
                            len(d.find_elements(By.CSS_SELECTOR, "[class*='creative'], [id*='creative'], [class*='Creative'], [id*='Creative']")) > 0
                        )
                    )
                    logger.debug("Creative content detected")
                except TimeoutException:
                    # Log what we found for debugging
                    try:
                        img_count = len(self.driver.find_elements(By.TAG_NAME, "img"))
                        video_count = len(self.driver.find_elements(By.TAG_NAME, "video"))
                        has_creative_viewer = "CreativeViewer" in self.driver.page_source
                        logger.warning(f"Creative content timeout - found {img_count} images, {video_count} videos, CreativeViewer: {has_creative_viewer}")
                    except:
                        pass
                
                # Verify page loaded - check for error messages or empty content
                page_source = self.driver.page_source
                current_url = self.driver.current_url
                
                # Check if page has meaningful content
                if len(page_source) < 1000:
                    logger.warning(f"Page source is very short ({len(page_source)} chars) - may not have loaded properly")
                
                # Check for actual error messages in page (be more specific)
                error_indicators = [
                    'page not found',
                    '404 error',
                    'access denied',
                    'unauthorized access',
                    'session expired',
                    'please log in'
                ]
                page_lower = page_source.lower()
                if any(indicator in page_lower for indicator in error_indicators):
                    logger.warning(f"Possible error detected in page source for {creative_url}")
                elif 'error' in page_lower and len(page_source) < 2000:
                    # Only warn about "error" if page is very short (likely an error page)
                    logger.warning(f"Short page with 'error' keyword detected for {creative_url}")
                
                # Extract preview text
                try:
                    preview_text = self.driver.find_element(By.TAG_NAME, "body").text if self.driver else ""
                    if len(preview_text) < 50:
                        logger.warning(f"Preview text is very short ({len(preview_text)} chars) - page may not have loaded")
                except Exception as e:
                    logger.warning(f"Could not extract preview text: {e}")
                    preview_text = ""
                
                # Extract video URLs - try multiple methods
                video_urls = []
                import re
                
                # Method 1: Find video elements directly
                try:
                    video_elements = self.driver.find_elements(By.TAG_NAME, "video")
                    for video in video_elements:
                        src = video.get_attribute("src")
                        if src:
                            video_urls.append(src)
                        # Check for source elements inside video
                        sources = video.find_elements(By.TAG_NAME, "source")
                        for source in sources:
                            src = source.get_attribute("src")
                            if src:
                                video_urls.append(src)
                except Exception as e:
                    logger.debug(f"Error finding video elements: {e}")
                
                # Method 2: Regex on page source
                if 'source src=' in page_source:
                    source_matches = re.findall(r'source src="([^"]+)"', page_source)
                    video_urls.extend(source_matches)
                
                if 'evaliant.net' in preview_text:
                    evaliant_matches = re.findall(r'https://www\.evaliant\.net/creatives/[^\s]+', preview_text)
                    video_urls.extend(evaliant_matches)
                
                # Extract image URLs - try multiple methods
                image_urls = []
                
                # Method 1: Find img elements directly
                try:
                    img_elements = self.driver.find_elements(By.TAG_NAME, "img")
                    for img in img_elements:
                        src = img.get_attribute("src")
                        if src:
                            if src.startswith('/'):
                                full_url = f"https://app.vivvix.com{src}"
                            elif not src.startswith('http'):
                                full_url = f"https://app.vivvix.com/{src}"
                            else:
                                full_url = src
                            if full_url not in image_urls and ('CreativeViewer' in full_url or 'creative' in full_url.lower() or 'image' in full_url.lower()):
                                image_urls.append(full_url)
                except Exception as e:
                    logger.debug(f"Error finding image elements: {e}")
                
                # Method 2: Regex on page source
                if 'CreativeViewer.axd' in page_source:
                    image_matches = re.findall(r'([^"\s]+CreativeViewer\.axd[^"\s]*)', page_source)
                    for url in image_matches:
                        if url.startswith('/'):
                            full_url = f"https://app.vivvix.com{url}"
                        else:
                            full_url = url
                        if full_url not in image_urls:
                            image_urls.append(full_url)
                
                img_src_matches = re.findall(r'<img[^>]+src="([^"]+)"', page_source)
                for url in img_src_matches:
                    if url.startswith('/'):
                        full_url = f"https://app.vivvix.com{url}"
                    elif not url.startswith('http'):
                        full_url = f"https://app.vivvix.com/{url}"
                    else:
                        full_url = url
                    if full_url not in image_urls and ('CreativeViewer' in full_url or 'creative' in full_url.lower() or 'image' in full_url.lower()):
                        image_urls.append(full_url)
                
                # Extract audio URLs (for radio creatives).
                # Audio may be hosted on any CDN, so domain filtering is relaxed.
                audio_urls = []
                _audio_ext_re = re.compile(
                    r'\.(mp3|wav|aac|ogg|oga|flac|m4a|wma|opus)(\?[^"\'>\s]*)?$',
                    re.IGNORECASE,
                )
                _audio_url_re = re.compile(
                    r'\.(?:mp3|wav|aac|ogg|oga|flac|m4a|wma|opus)(?:[?#][^\s"\'<>]*)?',
                    re.IGNORECASE,
                )

                # Method 1: <audio> elements and their <source> children
                try:
                    for audio_el in self.driver.find_elements(By.TAG_NAME, "audio"):
                        for attr in ("src", "data-src", "data-url", "data-audio"):
                            val = audio_el.get_attribute(attr)
                            if val:
                                audio_urls.append(val)
                        for source_el in audio_el.find_elements(By.TAG_NAME, "source"):
                            for attr in ("src", "data-src"):
                                val = source_el.get_attribute(attr)
                                if val:
                                    audio_urls.append(val)
                except Exception as _e:
                    logger.debug("Audio element search error: %s", _e)

                # Method 2: any element with a data-src / data-audio / data-url
                # that resolves to an audio file extension
                try:
                    for attr in ("data-src", "data-audio", "data-audio-url", "data-url", "data-file"):
                        for el in self.driver.find_elements(By.CSS_SELECTOR, f"[{attr}]"):
                            val = el.get_attribute(attr) or ""
                            if _audio_url_re.search(val.split("?")[0]):
                                audio_urls.append(val)
                except Exception as _e:
                    logger.debug("Audio data-attr search error: %s", _e)

                # Method 3: src/href attributes in raw HTML pointing to audio files
                audio_urls.extend(re.findall(
                    r'(?:src|href|url)\s*[=:]\s*["\']([^"\']+\.(?:mp3|wav|aac|ogg|oga|flac|m4a|wma|opus)[^"\']*)["\']',
                    page_source,
                    re.IGNORECASE,
                ))

                # Method 4: bare URLs in inline JS / JSON (e.g. "audioUrl":"https://...")
                audio_urls.extend(re.findall(
                    r'["\']?(https?://[^\s"\'<>]+\.(?:mp3|wav|aac|ogg|oga|flac|m4a|wma|opus)(?:[?#][^\s"\'<>]*)?)["\']?',
                    page_source,
                    re.IGNORECASE,
                ))

                # Method 5: evaliant.net creative links anywhere in page source or preview
                for haystack in (page_source, preview_text):
                    if "evaliant.net" in haystack:
                        audio_urls.extend(re.findall(
                            r'https?://[^\s"\'<>]*evaliant\.net[^\s"\'<>]*\.(?:mp3|wav|aac|ogg|oga|flac|m4a)',
                            haystack,
                            re.IGNORECASE,
                        ))

                # Clean and normalize URLs - remove localhost, fix &amp;, filter invalid URLs
                def clean_url(url: str, allow_any_domain: bool = False) -> Optional[str]:
                    """Clean and normalize a URL."""
                    if not url:
                        return None
                    
                    # Normalize HTML entities
                    from core.downloader import normalise_url
                    url = normalise_url(url)
                    
                    # Fix localhost URLs - replace localhost with app.vivvix.com
                    if '/localhost/' in url:
                        url = url.replace('/localhost/', '/')
                        logger.debug(f"Fixed localhost URL: {url}")
                    
                    # Skip invalid URLs
                    if 'localhost' in url.lower() and 'app.vivvix.com' not in url:
                        logger.debug(f"Skipping invalid localhost URL: {url}")
                        return None
                    
                    # Ensure URL is absolute
                    if url.startswith('/'):
                        url = f"https://app.vivvix.com{url}"
                    elif not url.startswith('http'):
                        url = f"https://app.vivvix.com/{url}"
                    
                    # Audio URLs may be on any CDN — only enforce domain filter
                    # for image/video where we expect vivvix/evaliant hosting.
                    if not allow_any_domain:
                        if 'vivvix.com' not in url and 'evaliant.net' not in url:
                            logger.debug(f"Skipping non-vivvix URL: {url}")
                            return None
                    
                    return url
                
                # Clean all URLs
                image_urls = [url for url in [clean_url(u) for u in image_urls] if url]
                video_urls = [url for url in [clean_url(u) for u in video_urls] if url]
                # Audio: allow any domain since radio ads may be hosted anywhere
                audio_urls = [url for url in [clean_url(u, allow_any_domain=True) for u in audio_urls] if url]
                # Deduplicate
                audio_urls = list(dict.fromkeys(audio_urls))
                
                logger.info(
                    "Found %d image, %d video, %d audio URLs (after cleaning)",
                    len(image_urls), len(video_urls), len(audio_urls),
                )
                
                return {
                    'video_urls': list(set(video_urls)),
                    'image_urls': list(set(image_urls)),
                    'audio_urls': audio_urls,
                    'preview_text': preview_text,
                    'preview_html': page_source,
                    'extraction_successful': True,
                    'error': None
                }
                
            except Exception as e:
                logger.error(f"Error extracting media from {creative_url}: {e}")
                return {
                    'video_urls': [],
                    'image_urls': [],
                    'audio_urls': [],
                    'preview_text': '',
                    'preview_html': '',
                    'extraction_successful': False,
                    'error': str(e)
                }
    
    def get_auth(self) -> Optional[BrowserAuth]:
        """Get current authentication data."""
        return self._auth
    
    def refresh_auth(self) -> Optional[BrowserAuth]:
        """Refresh authentication data from current browser session."""
        if not self.driver or not self._initialized:
            return self._auth
        
        with self._lock:
            try:
                # Extract fresh cookies from current browser session
                cookies = {}
                for cookie in self.driver.get_cookies():
                    cookies[cookie['name']] = cookie['value']
                
                # Update auth with fresh cookies
                if self._auth:
                    self._auth.cookies = cookies
                else:
                    headers = {
                        'User-Agent': self.driver.execute_script("return navigator.userAgent;"),
                    }
                    self._auth = BrowserAuth(
                        cookies=cookies,
                        headers=headers,
                        access_key=self._auth.access_key if self._auth else None
                    )
                
                logger.debug(f"Refreshed auth with {len(cookies)} cookies")
                return self._auth
            except Exception as e:
                logger.warning(f"Error refreshing auth: {e}")
                return self._auth
    
    def close(self):
        """Close browser, virtual display, and clean up temporary files."""
        import shutil

        if self.driver:
            try:
                self.driver.quit()
            except Exception as e:
                logger.warning(f"Error closing browser: {e}")
            finally:
                self.driver = None
                self._initialized = False

        # Stop Xvfb virtual display if we started one
        if self._virtual_display is not None:
            try:
                self._virtual_display.stop()
                logger.debug("Xvfb virtual display stopped")
            except Exception as e:
                logger.warning(f"Error stopping virtual display: {e}")
            finally:
                self._virtual_display = None

        # Clean up temporary user data directory
        if self._user_data_dir and Path(self._user_data_dir).exists():
            try:
                shutil.rmtree(self._user_data_dir)
                logger.debug(f"Cleaned up temporary user data directory: {self._user_data_dir}")
            except Exception as e:
                logger.warning(f"Could not clean up user data directory: {e}")
            finally:
                self._auth = None
