#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI Detection - Analyzes content for AI-related themes
This module does NOT import Streamlit.
"""

import os
import re
import time
import logging
import subprocess
from pathlib import Path
from typing import List, Optional, Dict, Tuple

# OCR deps
try:
    from PIL import Image
    import pytesseract
    OCR_AVAILABLE = True
except Exception:
    OCR_AVAILABLE = False

# OpenAI API
try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except Exception:
    OPENAI_AVAILABLE = False

logger = logging.getLogger(__name__)

# AI Brands - expanded list including variations found in data
AI_BRANDS = [
    "Google Gemini", "Microsoft Copilot", "Anthropic", "Adobe Firefly",
    "Adobe GenStudio", "Perplexity", "OpenAI", "Agentforce", "Einstein",
    "Apple Intelligence", "Grok", "Deepseek", "Google Deepmind Veo", "Alexa Plus",
    # Additional variations found in actual data
    "OpenAI ChatGPT", "ChatGPT", "Claude", "Amazon Alexa", "Alexa",
    "Google Ai", "Google Cloud Ai", "Salesforce Agentforce"
]
AI_BRANDS_UPPER = [b.upper() for b in AI_BRANDS]

# AI Terms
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


def text_is_ai(text: str, product_hint: str = "") -> bool:
    """Check if text contains AI-related content."""
    if not text:
        return False
    
    t = text.upper()
    
    # Direct AI keyword detection - be more strict to avoid false positives
    # "AI" at the start of text followed by a capital letter is likely a name, not the acronym
    # Only match "AI" when it's clearly the acronym in context
    
    # Check for "AI" with context indicators (AI-powered, AI technology, using AI, etc.)
    ai_context_patterns = [
        r'\bAI[-\s]?(POWERED|DRIVEN|BASED|ENABLED|ASSISTED|GENERATED|CREATED|BUILT|USING|WITH|TECHNOLOGY|TOOL|SYSTEM|PLATFORM|SERVICE|SOLUTION|FEATURE|CAPABILITY|ASSISTANT|CHATBOT|MODEL|ALGORITHM|ENGINE)\b',
        r'\b(POWERED|DRIVEN|USING|WITH|BY|VIA)\s+AI\b',
        r'\b(ARTIFICIAL\s+INTELLIGENCE|A\.I\.)\b',
    ]
    
    for pattern in ai_context_patterns:
        if re.search(pattern, t, re.IGNORECASE):
            return True
    
    # Check "AI IS/HAS/CAN..." but skip if "AI" at start is likely a name
    ai_verb_pattern = re.search(r'\bAI\s+(IS|HAS|CAN|WILL|DOES|HELPS|ENABLES|POWERS|CREATES|GENERATES)\b', t, re.IGNORECASE)
    if ai_verb_pattern:
        # Check if "AI" is at the start and likely a name
        if ai_verb_pattern.start() == 0:
            after_ai = t[ai_verb_pattern.end():].strip()
            name_words = ['TOUR', 'GUIDE', 'PLANS', 'VISIT', 'MUSEUM', 'NAME', 'PERSON', 'LOVE', 'LIFE', 'STORY', 'TALE', 'IS', 'WAS', 'WERE', 'A', 'AN', 'THE', 'COMMON']
            next_word = after_ai.split()[0] if after_ai else ''
            if next_word in name_words:
                # Likely a name - skip unless there are other indicators
                has_other_indicators = any(
                    re.search(pattern, t, re.IGNORECASE) for pattern in [
                        r'\bARTIFICIAL\s+INTELLIGENCE\b',
                        r'\bMACHINE\s+LEARNING\b',
                        r'\bAI[-\s]?(POWERED|DRIVEN|TECHNOLOGY)\b',
                    ]
                )
                if not has_other_indicators:
                    # False positive - skip
                    pass
                else:
                    return True
            else:
                return True
        else:
            return True
    
    # Also match standalone "AI" but NOT at the start of text when it's likely a name
    # (e.g., "Ai Tour Guide" should NOT match, but "using AI" should match)
    ai_standalone = re.search(r'\bAI\b', t)
    if ai_standalone:
        # If "AI" is at the very start, check if it's likely a name
        if ai_standalone.start() == 0:
            # Common patterns where "AI" at start is a name, not the acronym
            # Check if "AI" is immediately followed by space and common name words
            after_ai = t[ai_standalone.end():].strip()
            name_words = ['TOUR', 'GUIDE', 'PLANS', 'VISIT', 'MUSEUM', 'NAME', 'PERSON', 'LOVE', 'LIFE', 'STORY', 'TALE', 'IS', 'WAS', 'WERE']
            
            # Check if the word after "AI" is a name indicator
            next_word = after_ai.split()[0] if after_ai else ''
            is_likely_name = next_word in name_words
            
            if is_likely_name:
                # This is likely a name - don't match unless there are other AI indicators
                has_other_indicators = any(
                    re.search(pattern, t, re.IGNORECASE) for pattern in [
                        r'\bARTIFICIAL\s+INTELLIGENCE\b',
                        r'\bMACHINE\s+LEARNING\b',
                        r'\bAI[-\s]?(POWERED|DRIVEN|TECHNOLOGY)\b',
                    ]
                )
                if not has_other_indicators:
                    # Likely a false positive - skip this "AI" match, continue checking other patterns
                    ai_standalone = None  # Mark this match as invalid
                else:
                    return True
            else:
                # "AI" at start but not a name pattern - likely the acronym
                return True
        
        # Only return True if ai_standalone is still valid (not marked as false positive)
        if ai_standalone is not None:
            return True
    
    # Check for "A.I." or "A I" variations (but not standalone "AI" which is handled above)
    # Only match if there's a dot or space between A and I
    a_i_variations = re.search(r'\bA[.\s]+I\.?\b', t)
    if a_i_variations:
        return True
    
    # AI terms regex - but skip if "AI" at start is likely a name
    ai_terms_match = AI_TERMS_RE.search(text)
    if ai_terms_match:
        # Check if this is the "AI" pattern matching at the start as a name
        matched_text = ai_terms_match.group()
        if matched_text.upper() == "AI" and ai_terms_match.start() == 0:
            # This is "AI" at the start - check if it's likely a name
            after_ai = t[ai_terms_match.end():].strip()
            name_words = ['TOUR', 'GUIDE', 'PLANS', 'VISIT', 'MUSEUM', 'NAME', 'PERSON', 'LOVE', 'LIFE', 'STORY', 'TALE', 'IS', 'WAS', 'WERE']
            next_word = after_ai.split()[0] if after_ai else ''
            if next_word in name_words:
                # Likely a name - check for other indicators
                has_other_indicators = any(
                    re.search(pattern, t, re.IGNORECASE) for pattern in [
                        r'\bARTIFICIAL\s+INTELLIGENCE\b',
                        r'\bMACHINE\s+LEARNING\b',
                        r'\bAI[-\s]?(POWERED|DRIVEN|TECHNOLOGY)\b',
                    ]
                )
                if not has_other_indicators:
                    # False positive - skip this match
                    pass
                else:
                    return True
            else:
                return True
        else:
            # Not "AI" at start, or other AI term - safe to match
            return True
    
    # AI brands - check if any AI brand appears in the text
    # Use EXACT phrase matching with word boundaries to avoid false positives
    # (e.g., "Apple Inc" should NOT match "Apple Intelligence")
    # IMPORTANT: Company names alone (like "Google", "Apple", "Microsoft") NEVER match.
    # Only specific AI products/brands match (e.g., "Google Gemini", "Apple Intelligence").
    # This ensures "Google Pixel" or "Apple iPhone" don't match as AI.
    for brand in AI_BRANDS_UPPER:
        brand_words = brand.split()
        if len(brand_words) > 1:
            # For multi-word brands, require EXACT phrase match with word boundaries
            # This prevents "Apple Inc" from matching "Apple Intelligence"
            # Use word boundaries before first word and after last word
            # Also ensure words are separated by whitespace (not part of larger words)
            brand_pattern = r'(?<!\w)' + r'\s+'.join([re.escape(word) for word in brand_words]) + r'(?!\w)'
            if re.search(brand_pattern, t, re.IGNORECASE):
                return True
        else:
            # Single-word brands: use strict word boundaries to avoid partial matches
            # (?<!\w) = negative lookbehind (not preceded by word char)
            # (?!\w) = negative lookahead (not followed by word char)
            # Note: Single-word AI brands like "OpenAI", "Claude", "Gemini" are in AI_BRANDS
            # and will match here. Company names alone (like "Google") are NOT in AI_BRANDS
            # and will NOT match.
            brand_pattern = r'(?<!\w)' + re.escape(brand) + r'(?!\w)'
            if re.search(brand_pattern, t, re.IGNORECASE):
                return True
    
    # Product hint check - use same strict exact matching logic
    # IMPORTANT: Only exact AI brand matches in product hint. Company names alone never match.
    # Check both AI_BRANDS and additional_ai_terms in product_hint.
    if product_hint:
        product_upper = product_hint.upper()
        # Check AI_BRANDS in product hint
        for brand in AI_BRANDS_UPPER:
            brand_words = brand.split()
            if len(brand_words) > 1:
                # Exact phrase match with strict word boundaries
                brand_pattern = r'(?<!\w)' + r'\s+'.join([re.escape(word) for word in brand_words]) + r'(?!\w)'
                if re.search(brand_pattern, product_upper, re.IGNORECASE):
                    return True
            else:
                # Single-word brand with strict word boundaries
                brand_pattern = r'(?<!\w)' + re.escape(brand) + r'(?!\w)'
                if re.search(brand_pattern, product_upper, re.IGNORECASE):
                    return True
        
        # Also check additional_ai_terms in product hint (e.g., "Gemini", "Claude" alone)
        additional_ai_terms = [
            r'(?<!\w)CHATGPT(?!\w)', r'(?<!\w)GPT(?!\w)', r'(?<!\w)GEMINI(?!\w)', r'(?<!\w)CLAUDE(?!\w)',
            r'(?<!\w)COPILOT(?!\w)', r'(?<!\w)PERPLEXITY(?!\w)', r'(?<!\w)GROK(?!\w)', r'(?<!\w)CHATBOT(?!\w)',
            r'(?<!\w)ASSISTANT(?!\w)', r'(?<!\w)AUTOMATION(?!\w)', r'(?<!\w)NEURAL(?!\w)', r'(?<!\w)ALGORITHM(?!\w)',
            r'(?<!\w)GENERATIVE(?!\w)', r'(?<!\w)LLM(?!\w)', r'(?<!\w)GPT-\d+(?!\w)', r'(?<!\w)GPT\s*\d+(?!\w)',
            r'(?<!\w)DALL[E-]?(?!\w)', r'(?<!\w)MIDJOURNEY(?!\w)', r'(?<!\w)STABLE\s+DIFFUSION(?!\w)',
            r'(?<!\w)FIREFLY(?!\w)', r'(?<!\w)GENSTUDIO(?!\w)', r'(?<!\w)DEEPSEEK(?!\w)', r'(?<!\w)DEEPMIND(?!\w)',
            r'(?<!\w)VEO(?!\w)', r'(?<!\w)SORA(?!\w)', r'(?<!\w)RUNWAY(?!\w)', r'(?<!\w)PIKA(?!\w)'
        ]
        for pattern in additional_ai_terms:
            if re.search(pattern, product_upper, re.IGNORECASE):
                return True
    
    # Additional AI terms - use strict exact matching with word boundaries
    additional_ai_terms = [
        r'(?<!\w)CHATGPT(?!\w)', r'(?<!\w)GPT(?!\w)', r'(?<!\w)GEMINI(?!\w)', r'(?<!\w)CLAUDE(?!\w)',
        r'(?<!\w)COPILOT(?!\w)', r'(?<!\w)PERPLEXITY(?!\w)', r'(?<!\w)GROK(?!\w)', r'(?<!\w)CHATBOT(?!\w)',
        r'(?<!\w)ASSISTANT(?!\w)', r'(?<!\w)AUTOMATION(?!\w)', r'(?<!\w)NEURAL(?!\w)', r'(?<!\w)ALGORITHM(?!\w)',
        r'(?<!\w)GENERATIVE(?!\w)', r'(?<!\w)LLM(?!\w)', r'(?<!\w)GPT-\d+(?!\w)', r'(?<!\w)GPT\s*\d+(?!\w)',
        r'(?<!\w)DALL[E-]?(?!\w)', r'(?<!\w)MIDJOURNEY(?!\w)', r'(?<!\w)STABLE\s+DIFFUSION(?!\w)',
        r'(?<!\w)FIREFLY(?!\w)', r'(?<!\w)GENSTUDIO(?!\w)', r'(?<!\w)DEEPSEEK(?!\w)', r'(?<!\w)DEEPMIND(?!\w)',
        r'(?<!\w)VEO(?!\w)', r'(?<!\w)SORA(?!\w)', r'(?<!\w)RUNWAY(?!\w)', r'(?<!\w)PIKA(?!\w)'
    ]
    
    for pattern in additional_ai_terms:
        if re.search(pattern, t, re.IGNORECASE):
            return True
    
    # AI phrases - exact phrase matching (case-insensitive)
    ai_phrases = [
        'POWERED BY AI', 'AI POWERED', 'AI-POWERED', 'AI DRIVEN', 'AI-DRIVEN',
        'BUILT WITH AI', 'AI BUILT', 'USING AI', 'AI TECHNOLOGY',
        'ARTIFICIAL INTELLIGENCE', 'MACHINE LEARNING', 'DEEP LEARNING',
        'GENERATIVE AI', 'GEN AI', 'GENAI', 'GENERATIVE ARTIFICIAL INTELLIGENCE'
    ]
    
    # Use word boundaries to ensure exact phrase matching
    for phrase in ai_phrases:
        # Escape special regex characters and add word boundaries
        phrase_pattern = r'(?<!\w)' + re.escape(phrase) + r'(?!\w)'
        if re.search(phrase_pattern, t, re.IGNORECASE):
            return True
    
    return False


def ocr_image(path: str) -> str:
    """Extract text from image using OCR."""
    if not OCR_AVAILABLE:
        return ""
    
    try:
        if not Path(path).exists():
            return ""
        
        try:
            img = Image.open(path)
            img.verify()
        except Exception:
            return ""
        
        img = Image.open(path)
        if img.mode != 'L':
            img = img.convert('L')
        
        configs = [
            r'--oem 3 --psm 6',
            r'--oem 3 --psm 11',
            r'--oem 3 --psm 7',
        ]
        
        best_text = ""
        for config in configs:
            try:
                text = pytesseract.image_to_string(img, config=config).strip()
                if len(text) > len(best_text):
                    best_text = text
            except Exception:
                continue
        
        return best_text
        
    except Exception:
        return ""


def has_ffmpeg() -> bool:
    """Check if ffmpeg is available."""
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return True
    except Exception:
        return False


def extract_frames_from_video(video_path: str, output_dir: str, num_frames: int = 3) -> List[str]:
    """Extract frames from video using ffmpeg."""
    if not has_ffmpeg():
        return []
    
    try:
        frame_paths = []
        Path(output_dir).mkdir(exist_ok=True)
        
        duration_cmd = ["ffmpeg", "-i", video_path, "-hide_banner", "-f", "null", "-"]
        result = subprocess.run(duration_cmd, stderr=subprocess.PIPE, stdout=subprocess.PIPE, check=False, text=True)
        
        duration_sec = 5.0
        for line in result.stderr.split('\n'):
            if 'Duration: ' in line:
                match = re.search(r'Duration: (\d+):(\d+):(\d+\.\d+)', line)
                if match:
                    h, m, s = match.groups()
                    duration_sec = int(h) * 3600 + int(m) * 60 + float(s)
                    break
        
        for i in range(num_frames):
            timestamp = (duration_sec / (num_frames + 1)) * (i + 1)
            frame_path = Path(output_dir) / f"frame_{i}.jpg"
            
            cmd = [
                "ffmpeg", "-i", video_path,
                "-ss", str(timestamp),
                "-vframes", "1",
                "-q:v", "2",
                str(frame_path),
                "-y"
            ]
            
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            if frame_path.exists():
                frame_paths.append(str(frame_path))
        
        return frame_paths
        
    except Exception as e:
        logger.debug(f"Frame extraction failed: {e}")
        return []


def detect_ai_with_openai(text_content: str, api_key: Optional[str] = None, timeout: int = 60, max_retries: int = 3) -> Tuple[bool, str]:
    """
    Use OpenAI API to detect AI-related content.
    Returns (is_ai, status) where status is 'success', 'unavailable', or 'error'.
    
    Args:
        text_content: Text to analyze
        api_key: OpenAI API key (can also be set via OPENAI_API_KEY env var)
        timeout: Request timeout in seconds (default: 60, increased for better reliability)
        max_retries: Maximum number of retry attempts (default: 3, increased for connection errors)
    """
    # Check for API key in environment variable if not provided
    # Normalize: strip whitespace/newlines (fixes keys pasted with trailing newline)
    if api_key is not None:
        api_key = str(api_key).strip() or None
    if not api_key:
        api_key = os.environ.get('OPENAI_API_KEY')
        if api_key is not None:
            api_key = str(api_key).strip() or None

    if not OPENAI_AVAILABLE or not api_key:
        return (False, "unavailable")
    
    if not text_content or not text_content.strip():
        return (False, "unavailable")
    
    # Try with retries - use longer timeouts and more retries for connection issues
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            # Create client with timeout configuration
            # Use longer timeout for connection stability
            client = OpenAI(
                api_key=api_key,
                timeout=timeout,
                max_retries=0  # We handle retries manually
            )
            
            # GPT-3.5-turbo can handle up to 16k tokens (~12k characters)
            # Increased from 2000 to 8000 chars to include more OCR text
            # OCR text is appended last in all_text_parts, so it's included in the combined text
            max_chars = 8000
            if len(text_content) > max_chars:
                logger.warning(f"⚠️  Text length ({len(text_content)}) exceeds limit ({max_chars}), truncating")
                # Truncate but keep the end portion which includes OCR text (appended last)
                text_content = text_content[-max_chars:]
                logger.info(f"Truncated to last {max_chars} chars (prioritizing OCR content at end)")
            
            prompt = f"""
            Analyze the following text content from an advertisement and determine if it is related to AI (Artificial Intelligence) technology, products, or services.
            
            Consider these indicators:
            - Mentions of AI, artificial intelligence, machine learning, ML, deep learning
            - References to AI-powered features, capabilities, or tools
            - AI company names or products (OpenAI, ChatGPT, Google Gemini, Microsoft Copilot, etc.)
            - AI-related terminology (neural networks, algorithms, automation, intelligent, smart, etc.)
            - AI use cases (content generation, analysis, assistance, automation, etc.)
            
            Text content: "{text_content}"
            
            Respond with only "YES" if the content is AI-related, or "NO" if it is not AI-related.
            """
            
            response = client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "You are an expert at analyzing advertisement content to identify AI-related themes and technologies."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=10,
                temperature=0.1,
                timeout=timeout
            )
            
            result = response.choices[0].message.content.strip().upper()
            is_ai = result == "YES"
            if attempt > 0:
                logger.info(f"OpenAI API call succeeded on attempt {attempt + 1}")
            return (is_ai, "success")
            
        except Exception as e:
            last_error = e
            error_msg = str(e)
            error_type = type(e).__name__
            
            # Check if this is a connection error - use longer backoff
            is_connection_error = (
                "connection" in error_msg.lower() or 
                "network" in error_msg.lower() or 
                "Connection" in error_type or
                "APIConnectionError" in error_type
            )
            
            # Log detailed error information
            if attempt < max_retries:
                logger.warning(f"OpenAI API error on attempt {attempt + 1}/{max_retries + 1}: {error_type}: {error_msg}")
                # Wait before retry (exponential backoff)
                # Use longer backoff for connection errors
                backoff_time = (2 ** attempt) * (2 if is_connection_error else 1)
                logger.info(f"Waiting {backoff_time}s before retry...")
                time.sleep(backoff_time)
            else:
                logger.error(f"OpenAI API error after {max_retries + 1} attempts: {error_type}: {error_msg}")
    
    # All retries failed - categorize the error
    error_msg = str(last_error)
    error_type = type(last_error).__name__
    
    # Check for specific error types
    if "api_key" in error_msg.lower() or "authentication" in error_msg.lower() or "401" in error_msg:
        return (False, "api_key_error")
    elif "rate limit" in error_msg.lower() or "quota" in error_msg.lower() or "429" in error_msg:
        return (False, "rate_limit")
    elif "timeout" in error_msg.lower() or "timed out" in error_msg.lower() or "Timeout" in error_type:
        return (False, "timeout_error")
    elif "connection" in error_msg.lower() or "network" in error_msg.lower() or "Connection" in error_type or "APIConnectionError" in error_type:
        return (False, "connection_error")
    elif "ssl" in error_msg.lower() or "certificate" in error_msg.lower():
        return (False, "ssl_error")
    else:
        # Log the full error for debugging
        logger.error(f"Uncategorized OpenAI API error: {error_type}: {error_msg}")
        return (False, "api_error")


def analyse_assets(
    row_data: Dict,
    openai_api_key: Optional[str] = None,
    max_images: int = 3
) -> Dict:
    """
    Analyze downloaded assets for AI content.
    
    Args:
        row_data: Dict with creative data, downloaded files, etc.
        openai_api_key: OpenAI API key (optional)
        max_images: Max images to analyze
        
    Returns:
        Dict with analysis results including is_ai, ai_source, llm_status
    """
    result = {
        'is_ai': 'No',
        'ai_source': 'none',
        'llm_status': 'unavailable',
        'error': None
    }
    
    try:
        # Extract row index if available for logging
        row_idx = row_data.get('_row_index', 'unknown')
        
        creative_text = str(row_data.get('creative', '')) if row_data.get('creative') else ""
        product_text = str(row_data.get('product', '')) if row_data.get('product') else ""
        preview_text = str(row_data.get('preview_text', '')) if row_data.get('preview_text') else ""
        
        logger.info(f"[ANALYSIS {row_idx}] ========== STARTING ASSET ANALYSIS ==========")
        logger.info(f"[ANALYSIS {row_idx}]   Creative: {creative_text[:60] if creative_text else '(empty)'}...")
        logger.info(f"[ANALYSIS {row_idx}]   Product: {product_text[:60] if product_text else '(empty)'}...")
        logger.info(f"[ANALYSIS {row_idx}]   Preview text: {len(preview_text)} chars")
        
        # 1) Quick keyword check on creative/product (redundant but safe)
        logger.info(f"[ANALYSIS {row_idx}] STEP A1: Keyword check on creative/product (redundant safety check)...")
        keyword_check = text_is_ai(creative_text, product_text)
        logger.info(f"[ANALYSIS {row_idx}]   Result: {'✅ MATCH' if keyword_check else '❌ No match'}")
        
        if keyword_check:
            logger.info(f"[ANALYSIS {row_idx}] ✅ STEP A1 RESULT: AI detected - RETURNING EARLY")
            result['is_ai'] = 'Yes'
            result['ai_source'] = 'keyword/brand in creative/product'
            result['llm_status'] = 'not_needed'
            return result
        
        logger.info(f"[ANALYSIS {row_idx}] ❌ STEP A1 RESULT: No keyword match - continuing to OCR...")
        
        # 2) Collect all extracted text for API analysis
        # (Preview text is already checked in orchestrator with strict phrase matching,
        # so we skip keyword check here and include it in API call)
        # Filter out "Other Creatives" section from preview text to avoid false positives
        cleaned_preview_text = preview_text
        if preview_text:
            other_creatives_patterns = [
                r'Other\s+Creatives',
                r'Other\s+Ads',
                r'Related\s+Creatives',
                r'Similar\s+Creatives',
            ]
            for pattern in other_creatives_patterns:
                match = re.search(pattern, preview_text, re.IGNORECASE)
                if match:
                    # Keep only text before "Other Creatives" section
                    cleaned_preview_text = preview_text[:match.start()].strip()
                    logger.debug(f"Removed 'Other Creatives' section from preview text for LLM analysis")
                    break
        
        all_extracted_text = [creative_text, product_text]
        if cleaned_preview_text:
            all_extracted_text.append(cleaned_preview_text)
        
        # 3) OCR on downloaded images and collect text
        logger.info(f"[ANALYSIS {row_idx}] STEP A2: OCR on downloaded images...")
        downloaded_files = row_data.get('downloaded_files', [])
        image_files = [f for f in downloaded_files if f.endswith(('.jpg', '.jpeg', '.png', '.gif'))]
        
        logger.info(f"[ANALYSIS {row_idx}]   Image files to OCR: {len(image_files)}")
        
        ocr_texts = []
        for i, img_path in enumerate(image_files[:max_images]):
            logger.info(f"[ANALYSIS {row_idx}]   Processing image {i+1}/{len(image_files[:max_images])}: {img_path}")
            
            if not Path(img_path).exists():
                logger.warning(f"[ANALYSIS {row_idx}]     ❌ File does not exist: {img_path}")
                continue
            
            logger.info(f"[ANALYSIS {row_idx}]     Running OCR...")
            ocr_text = ocr_image(img_path)
            
            if ocr_text:
                logger.info(f"[ANALYSIS {row_idx}]     ✅ OCR extracted {len(ocr_text)} chars")
                logger.debug(f"[ANALYSIS {row_idx}]     OCR text snippet: {ocr_text[:150]}...")
                
                # Quick keyword check on OCR text
                ocr_keyword_check = text_is_ai(ocr_text, product_text)
                logger.info(f"[ANALYSIS {row_idx}]     Keyword check on OCR text: {'✅ MATCH' if ocr_keyword_check else '❌ No match'}")
                
                if ocr_keyword_check:
                    logger.info(f"[ANALYSIS {row_idx}] ✅ STEP A2 RESULT: AI detected in image OCR - RETURNING EARLY")
                    result['is_ai'] = 'Yes'
                    result['ai_source'] = 'image OCR (keyword match)'
                    result['llm_status'] = 'not_needed'
                    return result
                
                # Collect OCR text for API analysis
                ocr_texts.append(ocr_text)
            else:
                logger.warning(f"[ANALYSIS {row_idx}]     ❌ OCR returned no text")
        
        logger.info(f"[ANALYSIS {row_idx}]   Total OCR texts collected: {len(ocr_texts)}")
        
        # 4) Video frame extraction and OCR
        logger.info(f"[ANALYSIS {row_idx}] STEP A3: OCR on video frames...")
        # Extract more frames (10 instead of 3) to catch AI mentions that appear later in videos
        video_files = [f for f in downloaded_files if f.endswith(('.mp4', '.avi', '.mov', '.webm'))]
        
        logger.info(f"[ANALYSIS {row_idx}]   Video files found: {len(video_files)}")
        logger.info(f"[ANALYSIS {row_idx}]   OCR available: {OCR_AVAILABLE}")
        logger.info(f"[ANALYSIS {row_idx}]   FFmpeg available: {has_ffmpeg()}")
        
        if video_files and OCR_AVAILABLE and has_ffmpeg():
            video_path = video_files[0]
            logger.info(f"[ANALYSIS {row_idx}]   Processing video: {video_path}")
            
            if Path(video_path).exists():
                logger.info(f"[ANALYSIS {row_idx}]   Extracting 10 frames from video...")
                frames = extract_frames_from_video(video_path, "temporary_media/frames", num_frames=10)
                logger.info(f"[ANALYSIS {row_idx}]   Extracted {len(frames)} frames")
                
                for i, frame_path in enumerate(frames):
                    logger.info(f"[ANALYSIS {row_idx}]     Processing frame {i+1}/{len(frames)}: {frame_path}")
                    ocr_text = ocr_image(frame_path)
                    
                    if ocr_text:
                        logger.info(f"[ANALYSIS {row_idx}]     ✅ OCR extracted {len(ocr_text)} chars from frame")
                        logger.debug(f"[ANALYSIS {row_idx}]     OCR text snippet: {ocr_text[:150]}...")
                        
                        # Quick keyword check on video OCR text
                        video_ocr_keyword_check = text_is_ai(ocr_text, product_text)
                        logger.info(f"[ANALYSIS {row_idx}]     Keyword check on video OCR: {'✅ MATCH' if video_ocr_keyword_check else '❌ No match'}")
                        
                        if video_ocr_keyword_check:
                            logger.info(f"[ANALYSIS {row_idx}] ✅ STEP A3 RESULT: AI detected in video frame OCR - RETURNING EARLY")
                            result['is_ai'] = 'Yes'
                            result['ai_source'] = 'video frame OCR (keyword match)'
                            result['llm_status'] = 'not_needed'
                            return result
                        
                        # Collect video OCR text for API analysis
                        ocr_texts.append(ocr_text)
                    else:
                        logger.debug(f"[ANALYSIS {row_idx}]     ❌ OCR returned no text from frame")
            else:
                logger.warning(f"[ANALYSIS {row_idx}]   ❌ Video file does not exist: {video_path}")
        else:
            if not video_files:
                logger.info(f"[ANALYSIS {row_idx}]   No video files to process")
            elif not OCR_AVAILABLE:
                logger.warning(f"[ANALYSIS {row_idx}]   OCR not available - skipping video OCR")
            elif not has_ffmpeg():
                logger.warning(f"[ANALYSIS {row_idx}]   FFmpeg not available - skipping video OCR")
        
        logger.info(f"[ANALYSIS {row_idx}]   Total OCR texts (images + videos): {len(ocr_texts)}")
        
        # 5) Combine all extracted text for OpenAI API analysis
        logger.info(f"[ANALYSIS {row_idx}] STEP A4: Combining all extracted text for LLM...")
        # Include creative, product, preview, and all OCR text
        # IMPORTANT: OCR text is appended last so it can be prioritized if text is too long
        # Filter out empty strings before joining
        all_text_parts = [t for t in all_extracted_text + ocr_texts if t and t.strip()]
        all_text = " ".join(all_text_parts).strip()
        
        logger.info(f"[ANALYSIS {row_idx}]   Text parts breakdown:")
        logger.info(f"[ANALYSIS {row_idx}]     - Creative: {len(creative_text)} chars")
        logger.info(f"[ANALYSIS {row_idx}]     - Product: {len(product_text)} chars")
        logger.info(f"[ANALYSIS {row_idx}]     - Preview: {len(cleaned_preview_text)} chars")
        logger.info(f"[ANALYSIS {row_idx}]     - OCR texts: {len(ocr_texts)} texts, {sum(len(t) for t in ocr_texts)} total chars")
        logger.info(f"[ANALYSIS {row_idx}]   Combined text length: {len(all_text)} chars")
        
        # 6) OpenAI LLM analysis (if available and no keyword matches found)
        logger.info(f"[ANALYSIS {row_idx}] STEP A5: LLM analysis...")
        
        # Normalize API key (strip whitespace/newlines)
        openai_api_key_normalized = (str(openai_api_key).strip() or None) if openai_api_key else None

        if all_text and openai_api_key_normalized:
            logger.info(f"[ANALYSIS {row_idx}]   ✅ Conditions met: text available ({len(all_text)} chars) and API key present")
            logger.info(f"[ANALYSIS {row_idx}]   Calling OpenAI API...")
            
            # Use longer timeout and retries for better reliability
            # Increased timeout to 90s and retries to 3 for connection stability
            is_ai, llm_status = detect_ai_with_openai(all_text, openai_api_key_normalized, timeout=90, max_retries=3)
            
            result['llm_status'] = llm_status
            logger.info(f"[ANALYSIS {row_idx}]   LLM call completed with status: {llm_status}")
            
            if llm_status == 'success':
                logger.info(f"[ANALYSIS {row_idx}]   LLM response: {'✅ AI detected' if is_ai else '❌ Not AI'}")
                if is_ai:
                    result['is_ai'] = 'Yes'
                    result['ai_source'] = 'LLM analysis'
                    logger.info(f"[ANALYSIS {row_idx}] ✅ STEP A5 RESULT: AI detected by LLM")
                else:
                    logger.info(f"[ANALYSIS {row_idx}] ❌ STEP A5 RESULT: LLM determined NOT AI")
            else:
                logger.error(f"[ANALYSIS {row_idx}] ❌ STEP A5 RESULT: LLM call failed with status '{llm_status}' - marking as 'No' (may be false negative)")
                logger.error(f"[ANALYSIS {row_idx}]     This could be a false negative! Check network/API key.")
            
            return result
        elif not openai_api_key_normalized:
            # API key not provided
            result['llm_status'] = 'no_api_key'
            logger.error(f"[ANALYSIS {row_idx}] ❌ STEP A5 RESULT: API key not provided - skipping LLM analysis")
            logger.error(f"[ANALYSIS {row_idx}]     Available text: creative={bool(creative_text)}, product={bool(product_text)}, "
                        f"preview={bool(cleaned_preview_text)}, OCR={len(ocr_texts)} texts")
        elif not all_text:
            # No text to analyze
            result['llm_status'] = 'no_text'
            logger.error(f"[ANALYSIS {row_idx}] ❌ STEP A5 RESULT: No text available for LLM analysis")
            logger.error(f"[ANALYSIS {row_idx}]     creative={bool(creative_text)}, product={bool(product_text)}, "
                        f"preview={bool(cleaned_preview_text)}, downloaded_files={len(downloaded_files)}, "
                        f"OCR texts={len(ocr_texts)}")
        
        logger.info(f"[ANALYSIS {row_idx}] ========== ASSET ANALYSIS COMPLETE ==========")
        
        return result
        
    except Exception as e:
        row_idx = row_data.get('_row_index', 'unknown')
        logger.error(f"[ANALYSIS {row_idx}] ❌❌❌ EXCEPTION in analyse_assets: {e}")
        logger.exception(f"[ANALYSIS {row_idx}] Full traceback:")
        result['error'] = str(e)
        return result
