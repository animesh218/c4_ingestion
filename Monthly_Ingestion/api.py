from flask import Flask, jsonify, request, send_file
import os
import logging
from datetime import datetime
import traceback
import zipfile
import tempfile
import shutil
import pandas as pd
import requests
import json
import ast
import html
from bs4 import BeautifulSoup
from urllib.parse import quote
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Character Normalization Utilities ---
class CharacterNormalizer:
    """
    Handles character normalization for entity name comparison.
    
    Maps special characters between different system representations:
    - Global Preferences: Uses asterisk (*) for apostrophes - (SDMS_MASTER_DATA_LIST)
    - API: Uses actual apostrophes (') - (GENERIC META)
    - JSON Config: Stores standard apostrophes (')
    
    This normalizer ensures consistent comparison across systems.
    """
    
    # Character mapping rules (can be extended for other character pairs)
    CHARACTER_MAP = {
        "'": "*",      # Apostrophe to asterisk
        "'": "*",      # Right single quotation mark to asterisk
        "'": "*",      # Left single quotation mark to asterisk
    }
    
    @staticmethod
    def normalize_for_comparison(value):
        """
        Normalize a string for comparison across systems.
        
        Converts all special quote characters to a canonical form (asterisk)
        for consistent matching.
        
        Args:
            value (str): String to normalize
            
        Returns:
            str: Normalized string
        """
        if not isinstance(value, str):
            return str(value) if value is not None else ""
        
        normalized = value
        for original_char, replacement_char in CharacterNormalizer.CHARACTER_MAP.items():
            normalized = normalized.replace(original_char, replacement_char)
        
        return normalized
    
    @staticmethod
    def compare_names(name1, name2):
        """
        Compare two names after normalization.
        
        Returns True if both names normalize to the same value.
        
        Args:
            name1 (str): First name
            name2 (str): Second name
            
        Returns:
            bool: True if names match after normalization
        """
        return CharacterNormalizer.normalize_for_comparison(name1) == CharacterNormalizer.normalize_for_comparison(name2)
    
    @staticmethod
    def normalize_list(items):
        """
        Normalize a list of strings for comparison.
        
        Args:
            items (list): List of strings
            
        Returns:
            list: Normalized strings
        """
        return [CharacterNormalizer.normalize_for_comparison(item) for item in items if item]

class VoiroAPI:
    def __init__(self, username=None, password=None):
        self.username = username
        self.password = password
        self.session = None
        self.authenticated = False
        self.load_cache()

    def load_cache(self):
        """Initialize cache for metadata"""
        self._cache = {
            'properties': None,
            'pages': None,
            'bus': None,
            'last_updated': None,
            'cache_duration': 1200  # 20 minutes cache duration
        }

    def authenticate(self):
        """Authenticate with the Voiro platform"""
        if not self.username or not self.password:
            raise ValueError("Username and password are required")
        
        if not self.session:
            self.session = create_authenticated_session(self.username, self.password)
            self.authenticated = True

    def _get_metadata(self, entity_type):
        """Get metadata for a specific entity type from cache or API"""
        if not self.authenticated:
            self.authenticate()

        # Use a map for correct pluralization
        cache_key_map = {
            'property': 'properties',
            'page': 'pages',
            'bu': 'bus'
        }
        cache_key = cache_key_map.get(entity_type)
        if not cache_key:
            raise ValueError(f"Invalid entity type for caching: {entity_type}")
        
        # Use cached data if available
        if self._cache.get(cache_key) is not None:
            return self._cache[cache_key]

        # Map entity type to URL
        url_map = {
            'property': PROPERTY_API_URL,
            'page': PAGE_API_URL,
            'bu': BU_API_URL
        }

        url = url_map.get(entity_type)
        if not url:
            raise ValueError(f"Invalid entity type: {entity_type}")

        # Fetch data from API
        headers = {'x-requested-with': 'XMLHttpRequest'}
        response = self.session.get(url, headers=headers, timeout=15)
        response.raise_for_status()

        results = response.json().get("results", [])
        entities = [{k: v for k, v in item.items()} for item in results]
        
        # Cache the results
        self._cache[cache_key] = entities
        return entities

    def get_properties(self):
        """Get all properties"""
        return self._get_metadata('property')

    def get_pages(self):
        """Get all pages"""
        return self._get_metadata('page')

    def get_bus(self):
        """Get all business units"""
        return self._get_metadata('bu')

    def get_global_preferences(self):
        """Get global preferences for master data list"""
        if not self.authenticated:
            self.authenticate()

        preference_to_search = 'sdms_master_data_list'
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_to_search)}"

        response = self.session.get(search_url, timeout=15)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'html.parser')
        link = (soup.select_one('#result_list th.field-verbose_name a') or
                soup.select_one('#result_list .field-verbose_name a') or
                soup.select_one('#result_list a[href*="change"]'))

        if not link or not link.get('href'):
            raise RuntimeError("Could not find preference link in admin")

        change_page_url = f"{BASE_URL}{link['href']}"
        response = self.session.get(change_page_url, timeout=15)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'html.parser')
        raw_value_element = (soup.find("textarea", {"id": "id_raw_value"}) or
                            soup.find("input", {"id": "id_raw_value"}) or
                            soup.find("textarea", {"name": "raw_value"}) or
                            soup.find("input", {"name": "raw_value"}))

        if not raw_value_element:
            raise RuntimeError("Could not find raw_value field in admin")

        if raw_value_element.name == "input":
            current_raw_value_str = raw_value_element.get("value", "")
        else:
            current_raw_value_str = raw_value_element.get_text()

        return parse_raw_value_string(current_raw_value_str)

class MetadataValidator:
    def __init__(self, api):
        self.api = api
        self.validation_results = []
        
    # def _similar_name(self, name1, name2, threshold=0.85):
    #     """Check if two names are similar using Levenshtein distance"""
    #     from difflib import SequenceMatcher
    #     ratio = SequenceMatcher(None, name1.lower(), name2.lower()).ratio()
    #     return ratio > threshold
    
    # def _similar_name(self, name1, name2, threshold=0.85):
    #     """Check if two names are similar using Levenshtein distance (case-sensitive)"""
    #     from difflib import SequenceMatcher
    #     # Using case-sensitive comparison
    #     ratio = SequenceMatcher(None, name1, name2).ratio()
    #     return ratio > threshold
    
    def _similar_name(self, name1, name2, threshold=0.85):
        """Check if two names are similar using Levenshtein distance with case flexibility"""
        from difflib import SequenceMatcher
        
        # Try both case-sensitive and case-insensitive comparison
        # Use the higher similarity score
        ratio_sensitive = SequenceMatcher(None, name1, name2).ratio()
        ratio_insensitive = SequenceMatcher(None, name1.lower(), name2.lower()).ratio()
        
        # Use the better match
        ratio = max(ratio_sensitive, ratio_insensitive)
        
        return ratio > threshold
    
    # def _get_suggestions(self, name, entity_type):
    #     """Get suggestions for similar entity names, with case-sensitive comparison"""
    #     try:
    #         if entity_type == 'property':
    #             all_entities = [p['name'] for p in self.api.get_properties()]
    #         elif entity_type == 'page':
    #             all_entities = [p['name'] for p in self.api.get_pages()]
    #         elif entity_type == 'bu':
    #             all_entities = [b['name'] for b in self.api.get_bus()]
    #         else:
    #             return []
            
    #         # Find similar names using case-sensitive comparison
    #         # First, find exact name matches with different case
    #         exact_case_diff = [e for e in all_entities if e.lower() == name.lower() and e != name]
            
    #         # Then find similar names (also case-sensitive)
    #         similar_entities = [e for e in all_entities if self._similar_name(name, e) and e not in exact_case_diff]
            
    #         # Combine both lists, putting exact case differences first
    #         suggestions = exact_case_diff + [entity for entity in similar_entities if entity != name]
            
    #         return suggestions
    #     except Exception as e:
    #         logger.error(f"Error getting suggestions: {e}")
    #         return []
    
    def _get_suggestions(self, name, entity_type, limit=10):
        """Get suggestions for similar entity names, with improved matching logic."""
        try:
            # Get all entities based on type
            if entity_type == 'property':
                all_entities = [p['name'] for p in self.api.get_properties()]
            elif entity_type == 'page':
                all_entities = [p['name'] for p in self.api.get_pages()]
            elif entity_type == 'bu':
                all_entities = [b['name'] for b in self.api.get_bus()]
            else:
                return []

            # 1. Exact case-insensitive matches (highest priority)
            exact_case_diff = [e for e in all_entities 
                               if e.lower() == name.lower() and e != name]

            # 2. High-similarity matches
            similar_high = [e for e in all_entities 
                            if self._similar_name(name, e, threshold=0.85) 
                            and e != name 
                            and e not in exact_case_diff]

            # 3. Medium-similarity matches
            similar_medium = [e for e in all_entities 
                              if self._similar_name(name, e, threshold=0.70) 
                              and e != name 
                              and e not in exact_case_diff 
                              and e not in similar_high]

            # 4. Substring matches (useful for partial names)
            substring_matches = [e for e in all_entities 
                                 if (name.lower() in e.lower() or e.lower() in name.lower()) 
                                 and e != name 
                                 and e not in exact_case_diff 
                                 and e not in similar_high 
                                 and e not in similar_medium]

            # Combine all suggestions with priority
            suggestions = (
                exact_case_diff + 
                similar_high + 
                similar_medium + 
                substring_matches
            )

            # De-duplicate while preserving order
            seen = set()
            unique_suggestions = []
            for item in suggestions:
                if item not in seen:
                    seen.add(item)
                    unique_suggestions.append(item)
            
            # Limit the final number of suggestions
            return unique_suggestions[:limit]

        except Exception as e:
            logger.error(f"Error getting suggestions for '{name}': {e}")
            return []

    def validate_property(self, property_name):
        """Validate a property exists in both API and global preferences"""
        logger.info(f"Validating property: {property_name}")
        try:
            # Check API properties
            properties = self.api.get_properties()
            
            # Use character normalizer for consistent comparison
            api_property = next(
                (p for p in properties if CharacterNormalizer.compare_names(p.get('name'), property_name)),
                None
            )

            # Check global preferences
            global_prefs = self.api.get_global_preferences()
            global_properties = CharacterNormalizer.normalize_list(
                [p.strip() for p in global_prefs.get('properties', '').split(',') if p.strip()]
            )
            normalized_property_name = CharacterNormalizer.normalize_for_comparison(property_name)

            is_valid = True
            messages = []

            if not api_property:
                is_valid = False
                messages.append(f"Property '{property_name}' not found in API")

            if normalized_property_name not in global_properties:
                is_valid = False
                messages.append(f"Property '{property_name}' not found in global preferences")

            # Get similar property names for suggestions if invalid
            suggestions = []
            if not is_valid:
                all_properties = [p['name'] for p in self.api.get_properties()]
                suggestions = [p for p in all_properties if self._similar_name(property_name, p)]
                logger.info(f"Found {len(suggestions)} similar properties for '{property_name}'")

            result = {
                'entity_type': 'property',
                'name': property_name,
                'valid': is_valid,
                'messages': messages,
                'suggestions': suggestions,
                'timestamp': datetime.now().isoformat(),
                'trace_id': f'prop_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
            }
            
            logger.info(f"Property validation result: {json.dumps(result)}")
            return result

        except Exception as e:
            return {
                'entity_type': 'property',
                'name': property_name,
                'valid': False,
                'messages': [f"Validation error: {str(e)}"]
            }
        
    # def validate_page(self, page_name):
    #     """Validate a page exists in API"""
    #     try:
    #         pages = self.api.get_pages()
    #         page = next((p for p in pages if p.get('name') == page_name), None)

    #         is_valid = bool(page)
    #         messages = [] if is_valid else [f"Page '{page_name}' not found in API"]

    #         return {
    #             'entity_type': 'page',
    #             'name': page_name,
    #             'valid': is_valid,
    #             'messages': messages
    #         }

    #     except Exception as e:
    #         return {
    #             'entity_type': 'page',
    #             'name': page_name,
    #             'valid': False,
    #             'messages': [f"Validation error: {str(e)}"]
    #         }

    def validate_page(self, page_name):
        """Validate a page exists in API"""
        logger.info(f"Validating page: {page_name}")
        try:
            pages = self.api.get_pages()
            page = next((p for p in pages if p.get('name') == page_name), None)

            is_valid = bool(page)
            messages = [] if is_valid else [f"Page '{page_name}' not found in API"]

            # Get similar page names for suggestions if invalid
            suggestions = []
            if not is_valid:
                suggestions = self._get_suggestions(page_name, 'page')
                logger.info(f"Found {len(suggestions)} similar pages for '{page_name}'")

            result = {
                'entity_type': 'page',
                'name': page_name,
                'valid': is_valid,
                'messages': messages,
                'suggestions': suggestions,
                'timestamp': datetime.now().isoformat(),
                'trace_id': f'page_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
            }
            
            logger.info(f"Page validation result: {json.dumps(result)}")
            return result

        except Exception as e:
            return {
                'entity_type': 'page',
                'name': page_name,
                'valid': False,
                'messages': [f"Validation error: {str(e)}"],
                'suggestions': [],
                'timestamp': datetime.now().isoformat(),
                'trace_id': f'page_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
            }

    # def validate_bu(self, bu_name):
    #     """Validate a BU exists in both API and global preferences"""
    #     try:
    #         # Check API BUs
    #         bus = self.api.get_bus()
            
    #         # Convert input bu_name for API comparison (handle both ' and *)
    #         api_bu_name = bu_name.replace("'", "*")
    #         api_bu = next((b for b in bus if b.get('name').replace("'", "*") == api_bu_name), None)

    #         # Check global preferences
    #         global_prefs = self.api.get_global_preferences()
    #         global_bus = [b.strip().replace("'", "*") for b in global_prefs.get('bu', '').split(',') if b.strip()]

    #         is_valid = True
    #         messages = []

    #         if not api_bu:
    #             is_valid = False
    #             messages.append(f"BU '{bu_name}' not found in API")

    #         if api_bu_name not in global_bus:
    #             is_valid = False
    #             messages.append(f"BU '{bu_name}' not found in global preferences")

    #         return {
    #             'entity_type': 'bu',
    #             'name': bu_name,
    #             'valid': is_valid,
    #             'messages': messages
    #         }

    #     except Exception as e:
    #         return {
    #             'entity_type': 'bu',
    #             'name': bu_name,
    #             'valid': False,
    #             'messages': [f"Validation error: {str(e)}"]
    #         }
    def validate_bu(self, bu_name):
        """Validate a BU exists in both API and global preferences"""
        logger.info(f"Validating BU: {bu_name}")
        try:
            # Check API BUs
            bus = self.api.get_bus()
            
            # Use character normalizer for consistent comparison
            api_bu = next(
                (b for b in bus if CharacterNormalizer.compare_names(b.get('name'), bu_name)),
                None
            )

            # Check global preferences
            global_prefs = self.api.get_global_preferences()
            global_bus = CharacterNormalizer.normalize_list(
                [b.strip() for b in global_prefs.get('bu', '').split(',') if b.strip()]
            )
            normalized_bu_name = CharacterNormalizer.normalize_for_comparison(bu_name)

            is_valid = True
            messages = []

            if not api_bu:
                is_valid = False
                messages.append(f"BU '{bu_name}' not found in API")

            if normalized_bu_name not in global_bus:
                is_valid = False
                messages.append(f"BU '{bu_name}' not found in global preferences")

            # Get similar BU names for suggestions if invalid
            suggestions = []
            if not is_valid:
                suggestions = self._get_suggestions(bu_name, 'bu')
                logger.info(f"Found {len(suggestions)} similar BUs for '{bu_name}'")

            result = {
                'entity_type': 'bu',
                'name': bu_name,
                'valid': is_valid,
                'messages': messages,
                'suggestions': suggestions,
                'timestamp': datetime.now().isoformat(),
                'trace_id': f'bu_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
            }
            
            logger.info(f"BU validation result: {json.dumps(result)}")
            return result

        except Exception as e:
            return {
                'entity_type': 'bu',
                'name': bu_name,
                'valid': False,
                'messages': [f"Validation error: {str(e)}"],
                'suggestions': [],
                'timestamp': datetime.now().isoformat(),
                'trace_id': f'bu_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
            }

    def validate_all(self, properties=None, pages=None, bus=None):
        """Validate multiple entities at once with detailed trace information"""
        results = {
            'properties': [],
            'pages': [],
            'bus': [],
            'summary': {
                'total': 0,
                'valid': 0,
                'invalid': 0
            },
            'trace': {
                'timestamp': datetime.now().isoformat(),
                'validation_id': f'val_{datetime.now().strftime("%Y%m%d_%H%M%S")}',
                'environment': BASE_URL,
                'details': []
            },
            'suggestions': {}
        }

        # Validate properties
        if properties:
            for prop in properties:
                result = self.validate_property(prop)
                results['properties'].append(result)
                results['summary']['total'] += 1
                if result['valid']:
                    results['summary']['valid'] += 1
                else:
                    results['summary']['invalid'] += 1

        # Validate pages
        if pages:
            for page in pages:
                result = self.validate_page(page)
                results['pages'].append(result)
                results['summary']['total'] += 1
                if result['valid']:
                    results['summary']['valid'] += 1
                else:
                    results['summary']['invalid'] += 1

        # Validate BUs
        if bus:
            for bu in bus:
                result = self.validate_bu(bu)
                results['bus'].append(result)
                results['summary']['total'] += 1
                if result['valid']:
                    results['summary']['valid'] += 1
                else:
                    results['summary']['invalid'] += 1

        return results

app = Flask(__name__)

try:
    from mainn import DataPipelineController
except ImportError as e:
    logger.warning(f"Could not import DataPipelineController: {e}")
    logger.warning("The /api/pipeline/run endpoint will not work without this dependency.")

# --- Configuration for Voiro Platform Interaction ---
BASE_URL = os.getenv("MONTHLY_BASE_URL", "")
LOGIN_URL = f"{BASE_URL}/report_builder/api/api-auth/login/"
TOKEN_URL = f"{BASE_URL}/o/token/"
PROPERTY_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=property&start=0&length=1000"
PAGE_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=page&start=0&length=1000"
BU_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=bu&start=0&length=1000"
ADD_ENTITY_URL = f"{BASE_URL}/admin/sdms/genericmeta/add/"
INGESTION_URL = f"{BASE_URL}/core/genericDataIngestion/?data_file"


# --- Helper functions for Platform Interaction ---
def create_authenticated_session(username, password):
    """Create an authenticated session using username and password."""
    session = requests.Session()
    logger.info(f"Logging in user: {username} to {LOGIN_URL}")
    r1 = session.get(LOGIN_URL, timeout=10)
    r1.raise_for_status()
    soup = BeautifulSoup(r1.text, 'html.parser')
    token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
    if not token_input or not token_input.get('value'):
        raise RuntimeError("CSRF token not found on login page")
    csrf_token = token_input['value']
    login_payload = {
        "username": username, "password": password,
        "csrfmiddlewaretoken": csrf_token, "next": "/"
    }
    headers = {"Referer": LOGIN_URL}
    r2 = session.post(LOGIN_URL, data=login_payload, headers=headers, timeout=10)
    r2.raise_for_status()
    if "sessionid" not in session.cookies:
        if "Please enter a correct username and password" in r2.text:
            raise RuntimeError("Incorrect username or password")
        raise RuntimeError("Authentication failed, session cookie not found")
    logger.info("Login successful")
    return session

def get_bearer_token(username, password):
    """Get OAuth Bearer token for API authentication (used for submission)."""
    payload = {
        "username": username,
        "password": password,
        "grant_type": "password",
        "client_id": "voiro"
    }
    headers = {'Content-Type': 'application/json'}
    logger.info(f"Requesting bearer token from {TOKEN_URL} for user {username}")
    try:
        response = requests.post(TOKEN_URL, json=payload, headers=headers, timeout=15)
        response.raise_for_status()
        token_data = response.json()
        access_token = token_data.get('access_token')
        if not access_token:
            raise RuntimeError("Authentication successful, but no access token in response.")
        logger.info("Bearer token obtained successfully.")
        return access_token
    except requests.exceptions.HTTPError as e:
        logger.error(f"HTTP Error obtaining bearer token: {e.response.status_code} - {e.response.text}")
        if e.response.status_code == 400:
            raise RuntimeError("Incorrect username or password.")
        raise RuntimeError(f"Failed to get bearer token due to a server error: {e.response.status_code}")
    except Exception as e:
        logger.error(f"An unexpected error occurred in get_bearer_token: {e}")
        raise RuntimeError(f"An unexpected error occurred while trying to authenticate: {e}")

def get_django_admin_csrf_token(session, entity_type='property'):
    """Get CSRF token from Django admin page"""
    admin_add_page_url = f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}"
    response = session.get(admin_add_page_url, timeout=10)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
    if not token_input:
        raise RuntimeError("Could not parse Django admin CSRF token")
    return token_input['value']

def safe_dict_to_string(data):
    """
    Convert dict to string and replace apostrophes with asterisks.
    This handles special characters properly and matches Django's expected format.
    """
    try:
        json_str = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        parsed_data = json.loads(json_str)
        items = []
        for key, value in parsed_data.items():
            if isinstance(value, str):
                clean_value = value.replace("'", "*")
                items.append(f"'{key}': '{clean_value}'")
            else:
                items.append(f"'{key}': {repr(value)}")
        return f"{{{', '.join(items)}}}"
    except Exception as e:
        logger.error(f"Error converting dict to string: {e}")
        # Fallback: simple string conversion with quote replacement
        return str(data).replace("'", "*")

def parse_raw_value_string(raw_value_str):
    """
    Safely parse a raw value string that might contain special characters.
    Handles Django admin data with mixed quotes and asterisk replacements.
    """
    if not raw_value_str:
        return {}
    
    # Unescape HTML entities and strip whitespace
    clean_str = html.unescape(raw_value_str).strip()
    
    # Try standard parsing first (replace asterisks back to quotes)
    try:
        parse_str = clean_str.replace("*", "'")
        result = ast.literal_eval(parse_str)
        return result
    except (ValueError, SyntaxError):
        logger.warning("ast.literal_eval failed, attempting manual parse")
    
    # Fallback: Manual parsing for corrupted data
    try:
        # Remove outer quotes if present
        if clean_str.startswith("'") and clean_str.endswith("'"):
            clean_str = clean_str[1:-1]
        elif clean_str.startswith('"') and clean_str.endswith('"'):
            clean_str = clean_str[1:-1]
        
        # Remove curly braces
        if clean_str.startswith('{') and clean_str.endswith('}'):
            clean_str = clean_str[1:-1]
        
        result = {}
        current_key = None
        current_value = ""
        in_quotes = False
        quote_char = None
        
        i = 0
        while i < len(clean_str):
            char = clean_str[i]
            
            # Handle quote toggles
            if char in ["'", '"'] and (i == 0 or clean_str[i-1] != '\\'):
                if not in_quotes:
                    in_quotes = True
                    quote_char = char
                elif char == quote_char:
                    in_quotes = False
                    quote_char = None
            
            # Handle key-value separator (comma)
            if char == ',' and not in_quotes:
                if current_key and current_value:
                    clean_value = current_value.strip()
                    if clean_value.startswith("'") and clean_value.endswith("'"):
                        clean_value = clean_value[1:-1]
                    elif clean_value.startswith('"') and clean_value.endswith('"'):
                        clean_value = clean_value[1:-1]
                    result[current_key] = clean_value
                current_key = None
                current_value = ""
            # Handle key-value separator (colon)
            elif char == ':' and not in_quotes and current_key is None:
                key_part = current_value.strip()
                if key_part.startswith("'") and key_part.endswith("'"):
                    current_key = key_part[1:-1]
                elif key_part.startswith('"') and key_part.endswith('"'):
                    current_key = key_part[1:-1]
                else:
                    current_key = key_part
                current_value = ""
            else:
                current_value += char
            
            i += 1
        
        # Handle last key-value pair
        if current_key and current_value:
            clean_value = current_value.strip()
            if clean_value.startswith("'") and clean_value.endswith("'"):
                clean_value = clean_value[1:-1]
            elif clean_value.startswith('"') and clean_value.endswith('"'):
                clean_value = clean_value[1:-1]
            result[current_key] = clean_value
        
        if result:
            return result
    except Exception as e:
        logger.error(f"Manual parsing failed: {e}")
    
    return {}

def update_global_preferences(session, new_entity_name, entity_type):
    """
    Updates the global 'sdms_master_data_list' preference by adding a new entity.
    Supports both 'property' and 'bu' entity types.
    Returns the updated preferences dict on success, None on failure.
    """
    preference_to_search = 'sdms_master_data_list'
    
    try:
        # Step 1: Search for the preference
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_to_search)}"
        logger.info(f"Searching for preference at: {search_url}")
        
        response = session.get(search_url, timeout=15)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Find the link to the preference change page
        link = (soup.select_one('#result_list th.field-verbose_name a') or 
                soup.select_one('#result_list .field-verbose_name a') or
                soup.select_one('#result_list a[href*="change"]'))
        
        if not link or not link.get('href'):
            logger.error("Could not find preference link in admin")
            return None
        
        # Step 2: Navigate to the change page
        change_page_url = f"{BASE_URL}{link['href']}"
        logger.info(f"Navigating to change page: {change_page_url}")
        
        response = session.get(change_page_url, timeout=15)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Step 3: Find the raw_value field (could be input or textarea)
        raw_value_element = (soup.find("textarea", {"id": "id_raw_value"}) or 
                            soup.find("input", {"id": "id_raw_value"}) or
                            soup.find("textarea", {"name": "raw_value"}) or
                            soup.find("input", {"name": "raw_value"}))
        
        if not raw_value_element:
            logger.error("Could not find raw_value field in admin")
            return None
        
        # Get current raw value
        if raw_value_element.name == "input":
            current_raw_value_str = raw_value_element.get("value", "")
        else:
            current_raw_value_str = raw_value_element.get_text()
        
        logger.info(f"Current raw value (first 200 chars): {current_raw_value_str[:200]}...")
        
        # Step 4: Parse current preferences
        data = parse_raw_value_string(current_raw_value_str)
        
        if not data:
            logger.error("Failed to parse existing preference data")
            return None
        
        # Step 5: Determine field name based on entity type
        field_map = {'property': 'properties', 'bu': 'bu'}
        field_name = field_map.get(entity_type)
        
        if not field_name:
            logger.error(f"Invalid entity type for preference update: {entity_type}")
            return None
        
        # Ensure field exists
        if field_name not in data:
            data[field_name] = ""
        
        # Step 6: Add new entity to the list
        current_list = [item.strip() for item in data.get(field_name, '').split(',') if item.strip()]
        
        if new_entity_name in current_list:
            logger.info(f"Entity '{new_entity_name}' already exists in {field_name}")
            return data
        
        current_list.append(new_entity_name)
        current_list.sort()
        data[field_name] = ','.join(current_list)
        
        logger.info(f"Updated {field_name}: {data[field_name]}")
        
        # Step 7: Convert back to string format
        updated_raw_value_str = safe_dict_to_string(data)
        logger.info(f"Updated raw value (first 200 chars): {updated_raw_value_str[:200]}...")
        
        # Step 8: Find and parse the form
        form = soup.find('form', id='globalpreferencemodel_form') or soup.find('form', {'method': 'post'})
        
        if not form:
            logger.error("Could not find update form")
            return None
        
        # Step 9: Build form data
        update_payload = {}
        
        # Get CSRF token
        csrf_input = (form.find('input', {'name': 'csrfmiddlewaretoken'}) or 
                     soup.find('input', {'name': 'csrfmiddlewaretoken'}))
        
        if not csrf_input:
            logger.error("Could not find CSRF token")
            return None
        
        csrf_token = csrf_input.get('value', '')
        update_payload['csrfmiddlewaretoken'] = csrf_token
        
        # Extract all form fields
        for field in form.find_all(['input', 'textarea', 'select']):
            name = field.get('name')
            if not name:
                continue
            
            if field.name == 'select':
                selected_option = field.find('option', selected=True)
                if selected_option:
                    update_payload[name] = selected_option.get('value', '')
                else:
                    first_option = field.find('option')
                    update_payload[name] = first_option.get('value', '') if first_option else ''
            elif field.name == 'textarea':
                update_payload[name] = field.get_text()
            elif field.get('type') in ('checkbox', 'radio'):
                if field.has_attr('checked'):
                    update_payload[name] = field.get('value', 'on')
            elif field.get('type') not in ('submit', 'button', 'reset'):
                update_payload[name] = field.get('value', '')
        
        # Override with updated raw_value
        update_payload['raw_value'] = updated_raw_value_str
        update_payload['_save'] = 'Save'
        
        # Step 10: Submit the update
        headers = {
            'Referer': change_page_url,
            'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8',
            'Origin': BASE_URL,
            'X-CSRFToken': csrf_token,
        }
        
        logger.info("Submitting updated preferences...")
        update_resp = session.post(change_page_url, data=update_payload, headers=headers, 
                                   timeout=20, allow_redirects=False)
        
        if update_resp.status_code in [200, 302]:
            logger.info("Successfully updated global preferences")
            return data
        else:
            logger.error(f"Failed to update preferences. Status: {update_resp.status_code}")
            logger.error(f"Response: {update_resp.text[:500]}")
            return None
            
    except Exception as e:
        logger.error(f"Error in update_global_preferences: {e}", exc_info=True)
        return None

def delete_entity_by_name(session, entity_name, entity_type):
    """
    Helper function to delete an entity by name and type.
    This provides rollback capability when global preferences update fails.
    Returns True if deletion succeeded, False otherwise.
    """
    try:
        # Map entity type to API URL
        list_url_map = {
            'property': PROPERTY_API_URL,
            'bu': BU_API_URL,
            'page': PAGE_API_URL
        }
        
        list_url = list_url_map.get(entity_type)
        if not list_url:
            logger.error(f"Invalid entity type for deletion: {entity_type}")
            return False
        
        # Step 1: Find the entity by name
        logger.info(f"Searching for {entity_type} '{entity_name}' to delete...")
        response = session.get(list_url, timeout=10)
        response.raise_for_status()
        
        entities = response.json().get("results", [])
        target_entity = next((e for e in entities if e.get('name') == entity_name), None)
        
        if not target_entity:
            logger.warning(f"Entity '{entity_name}' not found for deletion")
            return False
        
        entity_id = target_entity.get('id')
        logger.info(f"Found entity '{entity_name}' with ID: {entity_id}")
        
        # Step 2: Get the delete page to retrieve CSRF token
        delete_url = f"{BASE_URL}/admin/sdms/genericmeta/{entity_id}/delete/"
        logger.info(f"Accessing delete page: {delete_url}")
        
        delete_page_response = session.get(delete_url, timeout=10)
        delete_page_response.raise_for_status()
        
        soup = BeautifulSoup(delete_page_response.text, 'html.parser')
        form = soup.find('form', {'method': 'post'})
        
        if not form:
            logger.error("Could not find delete confirmation form")
            return False
        
        csrf_input = form.find('input', {'name': 'csrfmiddlewaretoken'})
        if not csrf_input:
            logger.error("Could not find CSRF token in delete form")
            return False
        
        csrf_token = csrf_input.get('value')
        
        # Step 3: Submit the deletion
        delete_data = {
            'csrfmiddlewaretoken': csrf_token,
            'post': 'yes'
        }
        
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': delete_url,
            'Origin': BASE_URL
        }
        
        logger.info(f"Submitting deletion for entity '{entity_name}'...")
        delete_response = session.post(delete_url, data=delete_data, headers=headers, timeout=15)
        
        if delete_response.status_code in [200, 302]:
            logger.info(f"Successfully deleted entity '{entity_name}'")
            return True
        else:
            logger.error(f"Deletion failed with status: {delete_response.status_code}")
            return False
            
    except Exception as e:
        logger.error(f"Error during entity deletion: {e}", exc_info=True)
        return False

# --- Validation State Management ---
class ValidationState:
    def __init__(self):
        self._validation_cache = {}
        self._cache_duration = 10000  # 3 hours

    def set_validation_state(self, validation_id, state):
        """Store validation state with timestamp"""
        self._validation_cache[validation_id] = {
            'state': state,
            'timestamp': datetime.now(),
            'is_valid': state.get('results', {}).get('summary', {}).get('invalid', 1) == 0
        }

    def get_validation_state(self, validation_id):
        """Get validation state if it exists and is not expired"""
        if validation_id not in self._validation_cache:
            return None

        cached = self._validation_cache[validation_id]
        if (datetime.now() - cached['timestamp']).total_seconds() > self._cache_duration:
            del self._validation_cache[validation_id]
            return None

        return cached

    def clear_expired(self):
        """Clear expired validation states"""
        now = datetime.now()
        expired = [vid for vid, data in self._validation_cache.items()
                  if (now - data['timestamp']).total_seconds() > self._cache_duration]
        for vid in expired:
            del self._validation_cache[vid]

# Initialize global validation state manager
validation_state_manager = ValidationState()

# --- General Helper Functions ---
def clear_directory(directory_path):
    if os.path.exists(directory_path):
        for filename in os.listdir(directory_path):
            file_path = os.path.join(directory_path, filename)
            try:
                if os.path.isfile(file_path) or os.path.islink(file_path):
                    os.unlink(file_path)
                elif os.path.isdir(file_path):
                    shutil.rmtree(file_path)
            except Exception as e:
                logger.error(f'Failed to delete {file_path}. Reason: {e}')

def create_zip_from_directory(source_dir, zip_path):
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(source_dir):
            for file in files:
                file_path = os.path.join(root, file)
                arcname = os.path.relpath(file_path, source_dir)
                zipf.write(file_path, arcname)

# def parse_execution_log(log_entries):
#     return [entry if isinstance(entry, dict) else {'message': str(entry)} for entry in log_entries]

def parse_execution_log(log_entries):
    """
    Parses and de-duplicates log entries from the pipeline.
    It ensures that only the latest status for each unique 'step' is kept,
    preserving the order of their last appearance.
    """
    if not log_entries:
        return []

    # A dictionary will store the latest log for each step name.
    # In Python 3.7+, dicts preserve insertion order, which is perfect for this.
    ordered_logs = {}
    
    for entry in log_entries:
        # Basic normalization: ensure every log item is a dictionary.
        log_item = entry if isinstance(entry, dict) else {'message': str(entry)}

        step_name = log_item.get('step')

        if step_name:
            # If the log has a 'step', use it as a key.
            # This automatically overwrites any previous log for the same step
            # with the current (later) one. We strip whitespace to be safe.
            ordered_logs[step_name.strip()] = log_item
        else:
            # If there's no step name, it's a general message.
            # We create a unique key to prevent it from being overwritten.
            unique_key = f"message_{len(ordered_logs)}"
            ordered_logs[unique_key] = log_item

    # The final list of values will contain only the de-duplicated logs.
    return list(ordered_logs.values())


# --- API Endpoints ---

@app.route('/api/get-pages', methods=['POST'])
def get_pages():
    """Fetches a list of available 'page' entities."""
    logger.info("=== Get pages list requested ===")
    req_data = request.get_json()
    username, password = req_data.get('username'), req_data.get('password')

    if not all([username, password]):
        return jsonify({"success": False, "error": "Missing credentials"}), 400
    
    try:
        session = create_authenticated_session(username, password)
        headers = {'x-requested-with': 'XMLHttpRequest'}
        response = session.get(PAGE_API_URL, headers=headers, timeout=15)
        response.raise_for_status()
        
        results = response.json().get("results", [])
        page_names = sorted([item.get('name') for item in results if item.get('name')])
        
        return jsonify({"success": True, "pages": page_names})
    except Exception as e:
        logger.error(f"Error fetching pages: {str(e)}", exc_info=True)
        return jsonify({"success": False, "error": f"An error occurred: {str(e)}"}), 500
    
# @app.route('/api/add-entity', methods=['POST'])
# def add_entity():
#     """Add a new entity (property, page, or bu)"""
#     logger.info("=== Add entity requested ===")
#     req_data = request.get_json()
#     username = req_data.get('username')
#     password = req_data.get('password')
    
#     # Support both 'entity_data' and 'property_data' for backwards compatibility
#     entity_data = req_data.get('entity_data') or req_data.get('property_data', {})
    
#     if not all([username, password, entity_data]):
#         return jsonify({"success": False, "error": "Missing credentials or entity data"}), 400

#     name = entity_data.get('name')
#     entity_type = entity_data.get('entity_type')
    
#     if not all([name, entity_type]):
#         return jsonify({"success": False, "error": "Entity name and type are required"}), 400
    
#     if entity_type not in ['property', 'page', 'bu']:
#         return jsonify({"success": False, "error": "Invalid entity type. Must be 'property', 'page', or 'bu'"}), 400

#     try:
#         session = create_authenticated_session(username, password)
        
#         # --- Construct metadata based on entity type ---
#         meta_data_to_submit = {}
        
#         if entity_type == 'property':
#             page_name = entity_data.get('page_name')
#             if not page_name:
#                 return jsonify({"success": False, "error": "Page name is required for property type"}), 400
            
#             # Validate that page_name exists
#             logger.info(f"Validating page name: {page_name}")
#             headers = {'x-requested-with': 'XMLHttpRequest'}
#             try:
#                 page_response = session.get(PAGE_API_URL, headers=headers, timeout=15)
#                 page_response.raise_for_status()
                
#                 pages = page_response.json().get("results", [])
#                 page_names = [p.get('name') for p in pages if p.get('name')]
                
#                 if page_name not in page_names:
#                     available_pages = ', '.join(sorted(page_names[:10]))  # Show first 10
#                     return jsonify({
#                         "success": False, 
#                         "error": f"Invalid page name '{page_name}'. Please use one of the available pages.",
#                         "available_pages": sorted(page_names)
#                     }), 400
                
#                 meta_data_to_submit = {"page": page_name}
#                 logger.info(f"Page '{page_name}' validated successfully")
#             except Exception as e:
#                 logger.error(f"Failed to validate page: {e}")
#                 return jsonify({"success": False, "error": f"Failed to validate page: {str(e)}"}), 500
#         else:
#             # For 'bu' and 'page', use empty metadata or custom metadata if provided
#             meta_data_to_submit = entity_data.get('meta_data', {})
        
#         logger.info(f"Creating {entity_type} '{name}' with metadata: {meta_data_to_submit}")
        
#         # Get CSRF token from Django admin
#         csrf_token = get_django_admin_csrf_token(session, entity_type)

#         # Prepare form data
#         form_data = {
#             'csrfmiddlewaretoken': csrf_token,
#             'name': name,
#             'display_name': name,
#             'entity_type': entity_type,
#             'meta_data': json.dumps(meta_data_to_submit),
#             'initial-meta_data': '{}',
#             'is_active': 'on',
#             '_save': 'Save'
#         }

#         headers = {
#             'Content-Type': 'application/x-www-form-urlencoded',
#             'Referer': f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}",
#             'Origin': BASE_URL
#         }
        
#         logger.info(f"Submitting entity creation form to {ADD_ENTITY_URL}")
#         response = session.post(ADD_ENTITY_URL, data=form_data, headers=headers, 
#                                allow_redirects=False, timeout=15)

#         # Check response status
#         if response.status_code == 302:
#             logger.info(f"Entity '{name}' created successfully (302 redirect)")
#             message = f"{entity_type.capitalize()} '{name}' created successfully"
#         elif response.status_code == 200:
#             # Check for errors in the response
#             if 'errorlist' in response.text or 'error' in response.text.lower():
#                 logger.error(f"Entity creation returned 200 but with errors")
                
#                 # Try to extract specific error message
#                 soup = BeautifulSoup(response.text, 'html.parser')
#                 error_list = soup.find('ul', class_='errorlist')
                
#                 if error_list:
#                     error_msg = error_list.get_text(strip=True)
#                     logger.error(f"Extracted error: {error_msg}")
#                     return jsonify({
#                         "success": False, 
#                         "error": f"Creation failed: {error_msg}"
#                     }), 500
                
#                 # Generic error if we can't extract specific message
#                 return jsonify({
#                     "success": False, 
#                     "error": f"Entity '{name}' may already exist or validation failed."
#                 }), 500
#             else:
#                 # 200 without errors might still be success in some cases
#                 logger.warning(f"Received 200 status without clear errors")
#                 message = f"{entity_type.capitalize()} '{name}' created (status 200)"
#         else:
#             logger.error(f"Entity creation failed: {response.status_code}")
#             logger.error(f"Response text: {response.text[:500]}")
#             return jsonify({
#                 "success": False, 
#                 "error": f"Failed to create entity. HTTP status: {response.status_code}"
#             }), 500

#         # Update global preferences for property and bu types
#         updated_prefs_data = None
#         if entity_type in ['property', 'bu']:
#             logger.info(f"Updating global preferences for {entity_type} '{name}'...")
#             try:
#                 updated_prefs_data = update_global_preferences(session, name, entity_type)
                
#                 if updated_prefs_data:
#                     message += " and global preferences were updated successfully"
#                     logger.info("Global preferences updated successfully")
#                 else:
#                     logger.error("Failed to update global preferences - attempting rollback...")
                    
#                     # Attempt to rollback the entity creation
#                     rollback_success = delete_entity_by_name(session, name, entity_type)
                    
#                     if rollback_success:
#                         logger.info(f"Successfully rolled back creation of '{name}'")
#                         return jsonify({
#                             "success": False, 
#                             "error": "Failed to update global preferences. Entity creation has been rolled back."
#                         }), 500
#                     else:
#                         logger.error(f"CRITICAL: Failed to rollback creation of '{name}'")
#                         return jsonify({
#                             "success": False, 
#                             "error": f"CRITICAL: Entity '{name}' was created but global preferences update failed and rollback also failed. Please manually delete this entity and update preferences."
#                         }), 500
#             except Exception as pref_error:
#                 logger.error(f"Exception during preference update: {pref_error}", exc_info=True)
                
#                 # Attempt rollback on exception
#                 try:
#                     rollback_success = delete_entity_by_name(session, name, entity_type)
#                     if rollback_success:
#                         return jsonify({
#                             "success": False, 
#                             "error": f"Failed to update global preferences: {str(pref_error)}. Entity creation has been rolled back."
#                         }), 500
#                     else:
#                         return jsonify({
#                             "success": False, 
#                             "error": f"CRITICAL: Exception during preference update and rollback failed. Entity '{name}' may exist. Error: {str(pref_error)}"
#                         }), 500
#                 except Exception as rollback_error:
#                     logger.error(f"Exception during rollback: {rollback_error}", exc_info=True)
#                     return jsonify({
#                         "success": False, 
#                         "error": f"CRITICAL: Multiple failures. Original error: {str(pref_error)}, Rollback error: {str(rollback_error)}"
#                     }), 500

#         # Success response
#         response_data = {
#             "success": True, 
#             "message": message,
#             "entity_data": entity_data
#         }
        
#         if updated_prefs_data:
#             response_data["updated_global_preferences"] = updated_prefs_data
        
#         logger.info(f"Successfully completed entity creation for '{name}'")
#         return jsonify(response_data), 200
        
#     except requests.exceptions.RequestException as e:
#         logger.error(f"Network error in add_entity: {str(e)}", exc_info=True)
#         return jsonify({
#             "success": False, 
#             "error": f"Network error occurred: {str(e)}"
#         }), 500
#     except RuntimeError as e:
#         logger.error(f"Runtime error in add_entity: {str(e)}", exc_info=True)
#         return jsonify({
#             "success": False, 
#             "error": str(e)
#         }), 500
#     except Exception as e:
#         logger.error(f"Unexpected error in add_entity: {str(e)}", exc_info=True)
#         traceback.print_exc()
#         return jsonify({
#             "success": False, 
#             "error": f"An unexpected error occurred: {str(e)}"
#         }), 500

@app.route('/api/add-entity', methods=['POST'])
def add_entity():
    """Add a new entity (property, page, or bu)"""
    logger.info("=== Add entity requested ===")
    req_data = request.get_json()
    username = req_data.get('username')
    password = req_data.get('password')
    
    # Support both 'entity_data' and 'property_data' for backwards compatibility
    entity_data = req_data.get('entity_data') or req_data.get('property_data', {})
    
    if not all([username, password, entity_data]):
        return jsonify({"success": False, "error": "Missing credentials or entity data"}), 400

    name = entity_data.get('name')
    entity_type = entity_data.get('entity_type')
    
    if not all([name, entity_type]):
        return jsonify({"success": False, "error": "Entity name and type are required"}), 400
    
    if entity_type not in ['property', 'page', 'bu']:
        return jsonify({"success": False, "error": "Invalid entity type. Must be 'property', 'page', or 'bu'"}), 400

    try:
        session = create_authenticated_session(username, password)
        
        # --- First, get the add page to inspect the form ---
        admin_add_page_url = f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}"
        logger.info(f"Fetching admin add page: {admin_add_page_url}")
        
        response = session.get(admin_add_page_url, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Find the is_active field to determine correct value
        is_active_value = 'True'  # Default value
        is_active_field = soup.find('select', {'name': 'is_active'}) or soup.find('select', {'id': 'id_is_active'})
        
        if is_active_field:
            # Find the option that represents "True" or "Yes"
            options = is_active_field.find_all('option')
            for option in options:
                option_text = option.get_text().strip().lower()
                if option_text in ['yes', 'true', '1']:
                    is_active_value = option.get('value', 'True')
                    logger.info(f"Found is_active value from form: {is_active_value}")
                    break
        
        # Get CSRF token from the same page
        token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
        if not token_input or not token_input.get('value'):
            raise RuntimeError("CSRF token not found")
        csrf_token = token_input['value']
        
        # --- Construct metadata based on entity type ---
        meta_data_to_submit = {}
        
        if entity_type == 'property':
            page_name = entity_data.get('page_name')
            if not page_name:
                return jsonify({"success": False, "error": "Page name is required for property type"}), 400
            
            # Validate that page_name exists
            logger.info(f"Validating page name: {page_name}")
            headers = {'x-requested-with': 'XMLHttpRequest'}
            try:
                page_response = session.get(PAGE_API_URL, headers=headers, timeout=15)
                page_response.raise_for_status()
                
                pages = page_response.json().get("results", [])
                page_names = [p.get('name') for p in pages if p.get('name')]
                
                if page_name not in page_names:
                    available_pages = ', '.join(sorted(page_names[:10]))  # Show first 10
                    return jsonify({
                        "success": False, 
                        "error": f"Invalid page name '{page_name}'. Please use one of the available pages.",
                        "available_pages": sorted(page_names)
                    }), 400
                
                meta_data_to_submit = {"page": page_name}
                logger.info(f"Page '{page_name}' validated successfully")
            except Exception as e:
                logger.error(f"Failed to validate page: {e}")
                return jsonify({"success": False, "error": f"Failed to validate page: {str(e)}"}), 500
        else:
            # For 'bu' and 'page', use empty metadata or custom metadata if provided
            meta_data_to_submit = entity_data.get('meta_data', {})
        
        logger.info(f"Creating {entity_type} '{name}' with metadata: {meta_data_to_submit}")

        # Prepare form data with dynamically determined is_active value
        form_data = {
            'csrfmiddlewaretoken': csrf_token,
            'name': name,
            'display_name': name,
            'entity_type': entity_type,
            'meta_data': json.dumps(meta_data_to_submit),
            'initial-meta_data': '{}',
            'is_active': is_active_value,  # ✓ ALWAYS ACTIVE - Dynamically determined
            '_save': 'Save'
        }
        
        logger.info(f"Creating entity '{name}' (type: {entity_type}) with is_active: {form_data['is_active']}")

        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': admin_add_page_url,
            'Origin': BASE_URL
        }
        
        logger.info(f"Submitting entity creation form to {ADD_ENTITY_URL}")
        response = session.post(ADD_ENTITY_URL, data=form_data, headers=headers, 
                               allow_redirects=False, timeout=15)

        # Check response status
        if response.status_code == 302:
            logger.info(f"Entity '{name}' created successfully (302 redirect)")
            message = f"{entity_type.capitalize()} '{name}' created successfully with is_active=True"
        elif response.status_code == 200:
            # Check for errors in the response
            if 'errorlist' in response.text or 'error' in response.text.lower():
                logger.error(f"Entity creation returned 200 but with errors")
                
                # Try to extract specific error message
                soup = BeautifulSoup(response.text, 'html.parser')
                error_list = soup.find('ul', class_='errorlist')
                
                if error_list:
                    error_msg = error_list.get_text(strip=True)
                    logger.error(f"Extracted error: {error_msg}")
                    return jsonify({
                        "success": False, 
                        "error": f"Creation failed: {error_msg}"
                    }), 500
                
                # Generic error if we can't extract specific message
                return jsonify({
                    "success": False, 
                    "error": f"Entity '{name}' may already exist or validation failed."
                }), 500
            else:
                # 200 without errors might still be success in some cases
                logger.warning(f"Received 200 status without clear errors")
                message = f"{entity_type.capitalize()} '{name}' created (status 200) with is_active=True"
        else:
            logger.error(f"Entity creation failed: {response.status_code}")
            logger.error(f"Response text: {response.text[:500]}")
            return jsonify({
                "success": False, 
                "error": f"Failed to create entity. HTTP status: {response.status_code}"
            }), 500

        # Update global preferences for property and bu types
        updated_prefs_data = None
        if entity_type in ['property', 'bu']:
            logger.info(f"Updating global preferences for {entity_type} '{name}'...")
            try:
                updated_prefs_data = update_global_preferences(session, name, entity_type)
                
                if updated_prefs_data:
                    message += " and global preferences were updated successfully"
                    logger.info("Global preferences updated successfully")
                else:
                    logger.error("Failed to update global preferences - attempting rollback...")
                    
                    # Attempt to rollback the entity creation
                    rollback_success = delete_entity_by_name(session, name, entity_type)
                    
                    if rollback_success:
                        logger.info(f"Successfully rolled back creation of '{name}'")
                        return jsonify({
                            "success": False, 
                            "error": "Failed to update global preferences. Entity creation has been rolled back."
                        }), 500
                    else:
                        logger.error(f"CRITICAL: Failed to rollback creation of '{name}'")
                        return jsonify({
                            "success": False, 
                            "error": f"CRITICAL: Entity '{name}' was created but global preferences update failed and rollback also failed. Please manually delete this entity and update preferences."
                        }), 500
            except Exception as pref_error:
                logger.error(f"Exception during preference update: {pref_error}", exc_info=True)
                
                # Attempt rollback on exception
                try:
                    rollback_success = delete_entity_by_name(session, name, entity_type)
                    if rollback_success:
                        return jsonify({
                            "success": False, 
                            "error": f"Failed to update global preferences: {str(pref_error)}. Entity creation has been rolled back."
                        }), 500
                    else:
                        return jsonify({
                            "success": False, 
                            "error": f"CRITICAL: Exception during preference update and rollback failed. Entity '{name}' may exist. Error: {str(pref_error)}"
                        }), 500
                except Exception as rollback_error:
                    logger.error(f"Exception during rollback: {rollback_error}", exc_info=True)
                    return jsonify({
                        "success": False, 
                        "error": f"CRITICAL: Multiple failures. Original error: {str(pref_error)}, Rollback error: {str(rollback_error)}"
                    }), 500

        # Success response
        response_data = {
            "success": True, 
            "message": message,
            "entity_data": entity_data
        }
        
        if updated_prefs_data:
            response_data["updated_global_preferences"] = updated_prefs_data
        
        logger.info(f"Successfully completed entity creation for '{name}'")
        return jsonify(response_data), 200
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Network error in add_entity: {str(e)}", exc_info=True)
        return jsonify({
            "success": False, 
            "error": f"Network error occurred: {str(e)}"
        }), 500
    except RuntimeError as e:
        logger.error(f"Runtime error in add_entity: {str(e)}", exc_info=True)
        return jsonify({
            "success": False, 
            "error": str(e)
        }), 500
    except Exception as e:
        logger.error(f"Unexpected error in add_entity: {str(e)}", exc_info=True)
        traceback.print_exc()
        return jsonify({
            "success": False, 
            "error": f"An unexpected error occurred: {str(e)}"
        }), 500

@app.route('/api/pipeline/run', methods=['POST'])
def run_pipeline():
    """Runs the data pipeline and returns a log summary."""
    try:
        logger.info("=== Pipeline run requested ===")
        req = request.get_json() or {}
        selected_steps = req.get('selected_steps')
        mode = req.get('processing_mode', 'full')
        sheet_url = req.get('sheet_url')
        master_data_url = req.get('master_data_url')

        pipeline = DataPipelineController(sheet_url=sheet_url, master_data_url=master_data_url)
        
        # CLEAR PROCESSED DIRECTORY BEFORE RUNNING
        logger.info("Clearing processed directory before pipeline run...")
        clear_directory(pipeline.processed_path)
        logger.info("Processed directory cleared successfully")
        logger.info("Starting pipeline (cleanup handled internally)...")

        steps_to_run = selected_steps if mode == 'selective' and selected_steps else None
        success = pipeline.run_full_pipeline(steps_to_run)
        
        parsed_log = parse_execution_log(getattr(pipeline, 'execution_log', []))
        if not success:
            return jsonify({'error': 'Pipeline execution failed', 'log': parsed_log}), 500

        return jsonify({'message': 'Pipeline completed successfully', 'log': parsed_log}), 200
    except Exception as e:
        logger.error(f"Error in run_pipeline: {str(e)}", exc_info=True)
        return jsonify({
            'error': f'An unexpected error occurred: {str(e)}',
            'traceback': traceback.format_exc(), 'log': []
        }), 500

@app.route('/api/pipeline/available-steps', methods=['GET'])
def get_available_steps():
    """Get available processing steps for selective execution"""
    try:
        pipeline = DataPipelineController()
        available_steps = pipeline.get_available_processing_steps()
        return jsonify({
            'available_steps': available_steps,
            'message': 'Available processing steps retrieved successfully'
        }), 200
    except Exception as e:
        logger.error(f"Error getting available steps: {str(e)}")
        return jsonify({
            'error': f'Failed to get available steps: {str(e)}',
            'traceback': traceback.format_exc()
        }), 500

@app.route('/api/pipeline/download', methods=['GET'])
def download_files():
    """Downloads the most recently processed files as a ZIP."""
    try:
        processed_dir = DataPipelineController().processed_path
        if not os.path.exists(processed_dir) or not os.listdir(processed_dir):
            return jsonify({'error': 'Processed directory is empty. Run the pipeline first.'}), 404

        with tempfile.NamedTemporaryFile(delete=False, suffix='.zip') as temp_zip:
            create_zip_from_directory(processed_dir, temp_zip.name)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            return send_file(
                temp_zip.name,
                as_attachment=True,
                download_name=f"processed_files_{timestamp}.zip",
                mimetype='application/zip'
            )
    except Exception as e:
        logger.error(f"Failed to create ZIP file: {str(e)}", exc_info=True)
        return jsonify({'error': f'Failed to create ZIP file: {str(e)}'}), 500

@app.route('/api/validate-processed-data', methods=['POST'])
def validate_processed_data():
    """
    Validates all entities (properties, pages, BUs) found in processed CSV files
    against both generic metadata and global preferences.
    """
    logger.info("=== Processed data validation requested ===")
    req_data = request.get_json()
    
    username = req_data.get('username')
    password = req_data.get('password')
    
    if not all([username, password]):
        return jsonify({
            "success": False,
            "error": "Username and password are required"
        }), 400

    try:
        # Initialize API client and validator
        api_client = VoiroAPI(username, password)
        validator = MetadataValidator(api_client)
        
        # Get processed directory
        processed_dir = DataPipelineController().processed_path
        if not os.path.exists(processed_dir):
            return jsonify({
                "success": False,
                "error": "No processed data found. Please run the pipeline first."
            }), 404
        
        # Extract unique entities from all CSV files
        entities_to_validate = {
            'properties': set(),
            'pages': set(),
            'bus': set()
        }
        
        # Skip any files containing "validation" in the name
        csv_files = [f for f in os.listdir(processed_dir) 
                    if f.endswith('.csv') and 'validation' not in f.lower()]
        
        if not csv_files:
            return jsonify({
                "success": False,
                "error": "No CSV files found in processed directory"
            }), 404
        
        logger.info(f"Scanning {len(csv_files)} CSV files for entities...")
        
        for filename in csv_files:
            file_path = os.path.join(processed_dir, filename)
            try:
                df = pd.read_csv(file_path)
                
                # Extract properties (assuming column 'property' exists)
                if 'property' in df.columns:
                    properties = df['property'].dropna().unique()
                    entities_to_validate['properties'].update(properties)
                    logger.info(f"Found {len(properties)} unique properties in {filename}")
                
                # Extract pages (assuming column 'page' exists)
                if 'page' in df.columns:
                    pages = df['page'].dropna().unique()
                    entities_to_validate['pages'].update(pages)
                    logger.info(f"Found {len(pages)} unique pages in {filename}")
                
                # Extract BUs (assuming column 'bu' or 'business_unit' exists)
                for bu_col in ['bu', 'business_unit', 'BU']:
                    if bu_col in df.columns:
                        bus = df[bu_col].dropna().unique()
                        entities_to_validate['bus'].update(bus)
                        logger.info(f"Found {len(bus)} unique BUs in {filename}")
                        break
                        
            except Exception as e:
                logger.error(f"Error reading {filename}: {e}")
                continue
        
        # Convert sets to sorted lists
        entities_to_validate = {
            'properties': sorted(list(entities_to_validate['properties'])),
            'pages': sorted(list(entities_to_validate['pages'])),
            'bus': sorted(list(entities_to_validate['bus']))
        }
        
        logger.info(f"Total entities found - Properties: {len(entities_to_validate['properties'])}, "
                   f"Pages: {len(entities_to_validate['pages'])}, BUs: {len(entities_to_validate['bus'])}")
        
        # Validate all entities
        validation_results = validator.validate_all(
            properties=entities_to_validate['properties'],
            pages=entities_to_validate['pages'],
            bus=entities_to_validate['bus']
        )
        
        # Add extracted entities info to results
        validation_results['entities_found'] = entities_to_validate
        
        # Generate validation ID for tracking
        validation_id = f'val_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        
        # Store validation state
        validation_state_manager.set_validation_state(validation_id, {
            'results': validation_results,
            'metadata': {
                'timestamp': datetime.now().isoformat(),
                'user': username,
                'entities_validated': {
                    'properties': len(entities_to_validate['properties']),
                    'pages': len(entities_to_validate['pages']),
                    'bus': len(entities_to_validate['bus'])
                }
            }
        })
        
        # REMOVED: Entity validation report CSV generation
        # No longer creating entity_validation_report.csv
        
        logger.info("Entity validation completed - results stored in memory only")
        
        return jsonify({
            "success": True,
            "validation_id": validation_id,
            "results": validation_results,
            "submission_allowed": validation_results['summary']['invalid'] == 0
        }), 200

    except Exception as e:
        logger.error(f"Error during processed data validation: {e}", exc_info=True)
        return jsonify({
            "success": False,
            "error": f"Validation error: {str(e)}"
        }), 500
    
@app.route('/api/submit-data', methods=['POST'])
def submit_data():
    """Updated submit endpoint that requires validation_id"""
    logger.info("=== Data submission requested ===")
    req_data = request.get_json()
    username, password = req_data.get('username'), req_data.get('password')
    validation_id = req_data.get('validation_id')
    
    if not all([username, password]):
        return jsonify({"success": False, "error": "Username and password are required."}), 400
    
    if not validation_id:
        return jsonify({
            "success": False,
            "error": "Validation required. Please validate the data first before submission."
        }), 400
        
    # Check validation state
    validation_state = validation_state_manager.get_validation_state(validation_id)
    if not validation_state:
        return jsonify({
            "success": False,
            "error": "Invalid or expired validation ID. Please validate the data again."
        }), 400

    # Check if validation passed
    if not validation_state['is_valid']:
        invalid_count = validation_state['state']['results']['summary']['invalid']
        return jsonify({
            "success": False,
            "error": f"Cannot submit data - {invalid_count} validation issues found. Please fix all validation issues and try again.",
            "validation_results": validation_state['state']['results']
        }), 400

    try:
        processed_dir = DataPipelineController().processed_path
        if not os.path.exists(processed_dir) or not os.listdir(processed_dir):
            return jsonify({"success": False, "error": "Processed directory is empty."}), 404

        bearer_token = get_bearer_token(username, password)
        headers = {'Authorization': f'Bearer {bearer_token}'}
        
        # Get all CSV files and exclude any with "validation" in the name
        all_csv_files = [f for f in os.listdir(processed_dir) if f.endswith('.csv')]
        files_to_submit = [f for f in all_csv_files if 'validation' not in f.lower()]
        
        if not files_to_submit:
            return jsonify({
                "success": False, 
                "error": "No CSV files found to submit (excluding validation files)."
            }), 404

        logger.info(f"Found {len(files_to_submit)} files to submit (excluded validation files)")

        successful, failed, skipped = [], [], []

        for filename in files_to_submit:
            file_path = os.path.join(processed_dir, filename)
            try:
                # Read and validate the CSV
                df = pd.read_csv(file_path)
                
                # Convert date column and check for valid dates
                df['date'] = pd.to_datetime(df['date'], errors='coerce')
                df = df.dropna(subset=['date'])
                
                if df.empty or 'date' not in df.columns:
                    failed.append({
                        "file": filename, 
                        "reason": "No valid dates found in file."
                    })
                    continue

                # Get date range for post-save functions
                start_date = df['date'].min().strftime('%Y-%m-%d')
                end_date = df['date'].max().strftime('%Y-%m-%d')
                
                post_save_args = {
                    "sdms.utils.create_or_update_calculated_imps": {
                        "end_date": end_date, 
                        "start_date": start_date
                    },
                    "sdms.utils.create_or_update_revenue_in_sdms": {
                        "end_date": end_date, 
                        "start_date": start_date
                    }
                }
                
                # Submit the file
                with open(file_path, 'rb') as f:
                    files_payload = {
                        'data_file': (filename, f, 'text/csv'),
                        'ingestion_type': (None, 'function_based'),
                        'function_name': (None, 'sdms_data_ingestion'),
                        'content_type': (None, '1152'),
                        'post_save_func_args': (None, json.dumps(post_save_args))
                    }
                    
                    logger.info(f"Submitting {filename} (date range: {start_date} to {end_date})...")
                    response = requests.post(INGESTION_URL, files=files_payload, headers=headers, timeout=2100) #timeout 35 mins

                    if response.status_code == 200:
                        successful.append({
                            "file": filename, 
                            "response": response.json(),
                            "date_range": f"{start_date} to {end_date}",
                            "rows": len(df)
                        })
                        logger.info(f"✓ Successfully submitted {filename}")
                    else:
                        failed.append({
                            "file": filename, 
                            "status": response.status_code, 
                            "response": response.text[:1200] 
                        })
                        logger.error(f"✗ Failed to submit {filename}: HTTP {response.status_code}")
                        
            except pd.errors.EmptyDataError:
                failed.append({
                    "file": filename, 
                    "reason": "File is empty or cannot be read."
                })
            except Exception as e:
                failed.append({
                    "file": filename, 
                    "reason": f"Exception: {str(e)}"
                })
                logger.error(f"Error processing {filename}: {str(e)}", exc_info=True)

        # Log skipped validation files
        skipped_validation_files = [f for f in all_csv_files if 'validation' in f.lower()]
        for excluded_file in skipped_validation_files:
            skipped.append({
                "file": excluded_file,
                "reason": "Automatically excluded (validation file)"
            })

        # Prepare response
        response_data = {
            "success": True, 
            "message": "Submission process completed.",
            "successful_files": successful, 
            "failed_files": failed,
            "summary": {
                "total_files": len(files_to_submit),
                "successful": len(successful),
                "failed": len(failed),
                "skipped": len(skipped)
            },
            "validation_id": validation_id
        }
        
        if skipped:
            response_data["skipped_files"] = skipped

        logger.info(f"Submission complete: {len(successful)} successful, {len(failed)} failed, {len(skipped)} skipped")
        
        return jsonify(response_data), 200
        
    except Exception as e:
        logger.error(f"Error in submit_data: {e}", exc_info=True)
        return jsonify({
            "success": False, 
            "error": f"Submission error: {str(e)}"
        }), 500
    
@app.route('/api/entities/list', methods=['POST'])
def list_available_entities():
    """Returns all available entities from both API and global preferences"""
    logger.info("=== Entity listing requested ===")
    req_data = request.get_json()
    
    username = req_data.get('username')
    password = req_data.get('password')
    
    if not all([username, password]):
        return jsonify({
            "success": False,
            "error": "Username and password are required"
        }), 400

    try:
        api_client = VoiroAPI(username, password)
        
        # Fetch all entities
        properties = api_client.get_properties()
        pages = api_client.get_pages()
        bus = api_client.get_bus()
        global_prefs = api_client.get_global_preferences()

        # Process global preferences
        global_properties = [p.strip() for p in global_prefs.get('properties', '').split(',') if p.strip()]
        global_bus = [b.strip() for b in global_prefs.get('bu', '').split(',') if b.strip()]

        # Create comparison data
        property_comparison = {
            'api_only': [p['name'] for p in properties if p['name'] not in global_properties],
            'global_only': [p for p in global_properties if p not in [prop['name'] for prop in properties]],
            'both': [p['name'] for p in properties if p['name'] in global_properties]
        }

        bu_comparison = {
            'api_only': [b['name'] for b in bus if b['name'] not in global_bus],
            'global_only': [b for b in global_bus if b not in [bu['name'] for bu in bus]],
            'both': [b['name'] for b in bus if b['name'] in global_bus]
        }

        return jsonify({
            "success": True,
            "entities": {
                "properties": {
                    "available": [{'id': p['id'], 'name': p['name']} for p in properties],
                    "comparison": property_comparison
                },
                "pages": [
                    {'id': p['id'], 'name': p['name']} for p in pages
                ],
                "bus": {
                    "available": [{'id': b['id'], 'name': b['name']} for b in bus],
                    "comparison": bu_comparison
                }
            },
            "timestamp": datetime.now().isoformat()
        }), 200

    except Exception as e:
        logger.error(f"Error listing entities: {e}", exc_info=True)
        return jsonify({
            "success": False,
            "error": f"Failed to list entities: {str(e)}"
        }), 500

@app.route('/api/validation/metadata', methods=['POST'])
def validate_metadata():
    """Validates properties, pages, and BUs against the Voiro platform"""
    logger.info("=== Metadata validation requested ===")
    
    # Clear expired validation states
    validation_state_manager.clear_expired()
    req_data = request.get_json()
    
    username = req_data.get('username')
    password = req_data.get('password')
    
    if not all([username, password]):
        return jsonify({
            "success": False,
            "error": "Username and password are required"
        }), 400

    # Extract entities to validate
    properties = req_data.get('properties', [])
    pages = req_data.get('pages', [])
    bus = req_data.get('bus', [])

    if not any([properties, pages, bus]):
        return jsonify({
            "success": False,
            "error": "At least one entity type (properties, pages, or bus) must be provided for validation"
        }), 400

    try:
        # Initialize API client and validator
        api_client = VoiroAPI(username, password)
        validator = MetadataValidator(api_client)

        # Run validation
        validation_results = validator.validate_all(
            properties=properties,
            pages=pages,
            bus=bus
        )
        
        # Generate validation ID
        validation_id = f'val_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        
        # Store validation state
        validation_state_manager.set_validation_state(validation_id, {
            'results': validation_results,
            'metadata': {
                'timestamp': datetime.now().isoformat(),
                'user': username,
                'entities_validated': {
                    'properties': len(properties),
                    'pages': len(pages),
                    'bus': len(bus)
                }
            }
        })

        return jsonify({
            "success": True,
            "validation_id": validation_id,
            "results": validation_results,
            "submission_allowed": validation_results['summary']['invalid'] == 0
        }), 200

    except Exception as e:
        logger.error(f"Error during metadata validation: {e}", exc_info=True)
        return jsonify({
            "success": False,
            "error": f"Validation error: {str(e)}"
        }), 500


@app.route('/api/validation/summary', methods=['GET'])
def get_validation_summary():
    """Returns the validation summary data as JSON"""
    try:
        # Check BOTH output_path and processed_path
        controller = DataPipelineController()
        
        # Try processed_path first (most likely location)
        validation_file = os.path.join(controller.processed_path, "validation_summary.csv")
        
        # Fallback to output_path
        if not os.path.exists(validation_file):
            validation_file = os.path.join(controller.output_path, "validation_summary.csv")
        
        if not os.path.exists(validation_file):
            return jsonify({
                'message': 'No validation summary available.', 
                'validation_data': []
            }), 200  # Return 200 with empty data instead of 404
            
        df = pd.read_csv(validation_file)
        return jsonify({'validation_data': df.fillna('').to_dict(orient='records')}), 200
    except Exception as e:
        logger.error(f"Error loading validation summary: {e}", exc_info=True)
        return jsonify({
            'message': 'Error reading validation summary.', 
            'error': str(e),
            'validation_data': []
        }), 200  # Return 200 with empty data instead of 500


@app.route('/api/detailed-analysis', methods=['GET'])
def get_detailed_analysis():
    """Return the detailed_analysis.csv as JSON list of records (or an empty list)."""
    try:
        controller = DataPipelineController()
        # Look in processed_path first, then output_path
        detailed_file = os.path.join(controller.processed_path, "detailed_analysis.csv")
        if not os.path.exists(detailed_file):
            detailed_file = os.path.join(controller.output_path, "detailed_analysis.csv")

        if not os.path.exists(detailed_file):
            return jsonify({'message': 'No detailed analysis available.', 'data': []}), 200

        df = pd.read_csv(detailed_file)
        # Ensure numeric columns are converted to appropriate types for JSON
        if 'total_impressions' in df.columns:
            df['total_impressions'] = pd.to_numeric(df['total_impressions'], errors='coerce').fillna(0)
        if 'total_revenue' in df.columns:
            df['total_revenue'] = pd.to_numeric(df['total_revenue'], errors='coerce').fillna(0)

        return jsonify({'data': df.fillna('').to_dict(orient='records')}), 200
    except Exception as e:
        logger.error(f"Error loading detailed analysis: {e}", exc_info=True)
        return jsonify({'message': 'Error reading detailed analysis.', 'error': str(e), 'data': []}), 200


@app.route('/api/detailed-analysis/property', methods=['GET'])
def get_detailed_analysis_property():
    """Return property-wise allocation: property name, cumulative BU names, imps, revenue, page."""
    try:
        controller = DataPipelineController()
        # Look in processed_path first, then output_path
        detailed_file = os.path.join(controller.processed_path, "detailed_analysis.csv")
        if not os.path.exists(detailed_file):
            detailed_file = os.path.join(controller.output_path, "detailed_analysis.csv")

        if not os.path.exists(detailed_file):
            return jsonify({'message': 'No detailed analysis available.', 'data': []}), 200

        df = pd.read_csv(detailed_file)
        # Ensure numeric columns are converted to appropriate types
        if 'total_impressions' in df.columns:
            df['total_impressions'] = pd.to_numeric(df['total_impressions'], errors='coerce').fillna(0)
        if 'total_revenue' in df.columns:
            df['total_revenue'] = pd.to_numeric(df['total_revenue'], errors='coerce').fillna(0)

        # Group by property_name and page, aggregate BU names and sum imps/revenue
        grouped = df.groupby(['property_name', 'page'], dropna=False).agg({
            'bu': lambda x: ', '.join(sorted(set(str(b).strip() for b in x if str(b).strip()))),
            'total_impressions': 'sum',
            'total_revenue': 'sum'
        }).reset_index()

        # Rename for output
        grouped.columns = ['property_name', 'page', 'bu_cumulative', 'total_impressions', 'total_revenue']
        
        # Reorder columns to match spec: property name, bu (cumulative), imps, revenue, page
        grouped = grouped[['property_name', 'bu_cumulative', 'total_impressions', 'total_revenue', 'page']]
        grouped.columns = ['property_name', 'bu', 'total_impressions', 'total_revenue', 'page']

        return jsonify({'data': grouped.fillna('').to_dict(orient='records')}), 200
    except Exception as e:
        logger.error(f"Error loading property-wise analysis: {e}", exc_info=True)
        return jsonify({'message': 'Error reading property-wise analysis.', 'error': str(e), 'data': []}), 200

# --- Housekeeping Endpoints ---
@app.route('/')
def home():
    return send_file('static/index.html')

@app.route('/api/clear-processed', methods=['POST'])
def clear_processed_files():
    try:
        clear_directory(DataPipelineController().processed_path)
        return jsonify({'message': 'Processed directory cleared successfully'}), 200
    except Exception as e:
        return jsonify({'error': f'Failed to clear directory: {str(e)}'}), 500

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Endpoint not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal server error: {error}", exc_info=True)
    return jsonify({'error': 'Internal server error', 'message': str(error)}), 500

@app.route('/api/login/test', methods=['POST'])
def test_login():
    """Validates user credentials by attempting a login."""
    logger.info("Login test requested.")
    data = request.get_json()
    try:
        create_authenticated_session(data.get('username'), data.get('password'))
        return jsonify({"success": True, "message": "Login successful."})
    except Exception as e:
        logger.error(f"Login test failed: {e}", exc_info=False)
        return jsonify({"success": False, "error": str(e)}), 401

# if __name__ == '__main__':
#     host = os.environ.get('FLASK_HOST', '0.0.0.0')
#     port = int(os.environ.get('MONTHLY_APP_PORT', 8899))
#     debug = os.environ.get('FLASK_DEBUG', 'True').lower() == 'true'
#     print(f"Starting Flask API server on http://{host}:{port} (Debug: {debug})")
#     app.run(host=host, port=port, debug=debug)

if __name__ == '__main__':
    host = os.environ.get('FLASK_HOST', '0.0.0.0')
    port = int(os.environ.get('MONTHLY_APP_PORT', 8899))
    debug = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    
    # Disable reloader in Docker
    use_reloader = False
    
    print(f"Starting Flask API server on http://{host}:{port} (Debug: {debug})")
    app.run(host=host, port=port, debug=debug, use_reloader=use_reloader)