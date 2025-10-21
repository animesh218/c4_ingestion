import pandas as pd
import numpy as np
import warnings
import re
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

warnings.filterwarnings("ignore")


class DataValidationError(Exception):
    """Custom exception for data validation errors"""
    pass


@dataclass
class ProcessingConfig:
    """Configuration for data processing"""
    input_file: str
    output_file: Optional[str] = None
    mapping_file: str = "property.csv"
    folder_dir: Optional[str] = None
    
    def __post_init__(self):
        """Apply folder directory to all paths if specified"""
        if self.folder_dir:
            self.input_file = os.path.join(self.folder_dir, self.input_file)
            self.mapping_file = os.path.join(self.folder_dir, self.mapping_file)
            if self.output_file:
                self.output_file = os.path.join(self.folder_dir, self.output_file)


class CalendarManager:
    """Handles calendar file loading and date-event mapping"""
    
    DATE_FORMATS = ['%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d', '%d-%m-%Y', '%m-%d-%Y']
    DATE_COLUMN_NAMES = ['date', 'dates', 'day', 'calendar_date']
    EVENT_COLUMN_NAMES = ['event', 'events', 'event_name', 'festival', 'occasion']
    
    def __init__(self, input_dir: str):
        self.input_dir = input_dir
        self.date_event_mapping: Dict[str, str] = {}
    
    def find_calendar_file(self) -> Optional[str]:
        """Find calendar.csv in the input directory"""
        calendar_path = os.path.join(self.input_dir, 'calendar.csv')
        return calendar_path if os.path.exists(calendar_path) else None
    
    def load_calendar(self) -> bool:
        """Load calendar data and create date-event mappings"""
        calendar_file = self.find_calendar_file()
        
        if not calendar_file:
            print("! calendar.csv not found - events will be taken from input file")
            return False
        
        try:
            df = pd.read_csv(calendar_file)
            print(f"Calendar columns: {df.columns.tolist()}")
            
            date_col = self._identify_column(df, self.DATE_COLUMN_NAMES, 0)
            event_col = self._identify_column(df, self.EVENT_COLUMN_NAMES, 1)
            
            if not date_col or not event_col:
                print("! Could not identify date and event columns in calendar.csv")
                return False
            
            print(f"Using date column: '{date_col}', event column: '{event_col}'")
            self._build_mappings(df, date_col, event_col)
            
            print(f"✓ Loaded {len(self.date_event_mapping)} date-event mappings")
            return True
            
        except Exception as e:
            print(f"Warning: Error reading calendar data: {str(e)}")
            return False
    
    def _identify_column(self, df: pd.DataFrame, candidates: List[str], 
                        fallback_index: int) -> Optional[str]:
        """Identify column by name or fallback to index"""
        for col in df.columns:
            if col.lower().strip() in candidates:
                return col
        
        if len(df.columns) > fallback_index:
            return df.columns[fallback_index]
        
        return None
    
    def _build_mappings(self, df: pd.DataFrame, date_col: str, event_col: str):
        """Build date-to-event mappings with multiple date formats"""
        for _, row in df.iterrows():
            date_val = row[date_col]
            event_val = row[event_col]
            
            if pd.notna(date_val) and pd.notna(event_val):
                date_str = str(date_val).strip()
                event_str = str(event_val).strip()
                
                # Store original format
                self.date_event_mapping[date_str] = event_str
                
                # Try parsing and storing multiple formats
                for fmt in self.DATE_FORMATS:
                    try:
                        parsed_date = datetime.strptime(date_str, fmt)
                        for target_fmt in self.DATE_FORMATS:
                            formatted = parsed_date.strftime(target_fmt)
                            self.date_event_mapping[formatted] = event_str
                        break
                    except ValueError:
                        continue
    
    def get_event(self, date_val, default_event: str) -> str:
        """Get event from calendar or return default"""
        if not self.date_event_mapping:
            return default_event
        
        date_formats = self._generate_date_formats(date_val)
        
        for date_format in date_formats:
            if date_format in self.date_event_mapping:
                event = self.date_event_mapping[date_format]
                print(f"Found calendar event for {date_val}: {event}")
                return event
        
        print(f"No calendar event for {date_val}, using: {default_event}")
        return default_event
    
    def _generate_date_formats(self, date_val) -> List[str]:
        """Generate multiple date format strings for matching"""
        try:
            if isinstance(date_val, datetime):
                date_obj = date_val
            elif hasattr(date_val, 'date'):
                date_obj = datetime.combine(date_val, datetime.min.time())
            else:
                date_str = str(date_val).strip()
                date_obj = None
                for fmt in self.DATE_FORMATS:
                    try:
                        date_obj = datetime.strptime(date_str, fmt)
                        break
                    except ValueError:
                        continue
                
                if not date_obj:
                    return [str(date_val).strip()]
            
            return [str(date_val).strip()] + [date_obj.strftime(fmt) for fmt in self.DATE_FORMATS]
        except:
            return [str(date_val).strip()]


class PropertyMapper:
    """Handles property name normalization and page mapping"""
    
    def __init__(self, mapping_file_path: str):
        self.mapping_file_path = mapping_file_path
        self.property_to_page: Dict[str, str] = {}
        self.property_to_voiro: Dict[str, str] = {}
        self.voiro_to_property: Dict[str, str] = {}
    
    def load_mappings(self):
        """Load property-to-page mappings from CSV"""
        try:
            df = pd.read_csv(self.mapping_file_path, keep_default_na=False)
            
            required_cols = ['Property Name', 'Voiro Property Names', 'Page']
            missing_cols = [col for col in required_cols if col not in df.columns]
            if missing_cols:
                raise DataValidationError(
                    f"Property mapping file missing columns: {missing_cols}"
                )
            
            for _, row in df.iterrows():
                page = str(row['Page']).strip().upper()
                prop_name = str(row['Property Name'])
                voiro_name = str(row['Voiro Property Names']).strip()
                
                if prop_name.strip():
                    # Store multiple variations of the property name
                    self._add_property_variations(prop_name, page)
                    
                    if voiro_name:
                        normalized = self.normalize_name(prop_name)
                        # Store both mappings
                        self.property_to_voiro[normalized] = voiro_name
                        self.voiro_to_property[voiro_name] = normalized
            
            if not self.property_to_page:
                raise DataValidationError("No valid property mappings found")
            
            print(f"Loaded {len(self.property_to_page)} property-to-page mappings")
            
        except FileNotFoundError:
            raise DataValidationError(f"Property mapping file not found: {self.mapping_file_path}")
        except Exception as e:
            raise DataValidationError(f"Error loading property mappings: {e}")
    
    def _add_property_variations(self, prop_name: str, page: str):
        """Store normalized property name for robust matching (handles all variations)"""
        if not isinstance(prop_name, str) or not prop_name.strip():
            return
            
        # 1. Store the original string
        if prop_name.strip():
            self.property_to_page[prop_name.strip()] = page
        
        # 2. Store the normalized version
        normalized = self.normalize_name(prop_name)
        if normalized:
            self.property_to_page[normalized] = page
            
            # 3. Handle MSB variations
            msb_match = re.search(r'MSB\s*([0-9]+)', normalized, re.IGNORECASE)
            if msb_match:
                msb_num = msb_match.group(1)
                base = normalized[:msb_match.start()].strip()
                
                # Store all common variations
                variations = [
                    f"{base} MSB {msb_num}",  # With space
                    f"{base} MSB{msb_num}",   # Without space
                    f"{base}\nMSB {msb_num}",  # With newline
                    f"{base}\nMSB{msb_num}"    # Newline without space
                ]
                
                for var in variations:
                    self.property_to_page[var] = page
                    # Also store normalized version of each variation
                    self.property_to_page[self.normalize_name(var)] = page
                    
            # 4. Handle common word variations
            if 'page' in normalized.lower():
                # Store with and without 'Page'
                without_page = re.sub(r'\s*Page\s*', ' ', normalized, flags=re.IGNORECASE).strip()
                self.property_to_page[without_page] = page
    
    @staticmethod
    def normalize_name(name: str) -> str:
        """Normalize property name by properly handling line breaks and specific patterns"""
        if not isinstance(name, str):
            return ''
        
        # 1. Normalize line endings to \n
        normalized = name.replace('\r\n', '\n').replace('\r', '\n')
        
        # 2. Split into lines and process each line
        lines = [line.strip() for line in normalized.split('\n')]
        
        # 3. Remove empty lines
        lines = [line for line in lines if line]
        
        if not lines:
            return ''
        
        # 4. Special handling for known patterns
        if len(lines) > 1:
            # Handle "Home Living Page\nMSB 2" pattern
            if any('msb' in line.lower() for line in lines):
                # Find the MSB line
                for i, line in enumerate(lines):
                    if 'msb' in line.lower():
                        # Combine with previous line if it exists
                        if i > 0:
                            combined = lines[i-1] + ' ' + line
                            lines = lines[:i-1] + [combined] + lines[i+1:]
                            break
            
            # Handle "Luxe\nMSB 3" pattern
            if len(lines) == 2 and 'msb' in lines[1].lower():
                lines = [lines[0] + ' ' + lines[1]]
        
        # 5. Join remaining lines with space
        normalized = ' '.join(lines)
        
        # 6. Collapse multiple spaces
        normalized = ' '.join(normalized.split())
        
        # 7. Standardize MSB format (handle both "MSB 2" and "MSB2")
        normalized = re.sub(r'MSB\s+([0-9]+)', r'MSB\1', normalized, flags=re.IGNORECASE)
        
        # 8. Standard case handling for common words
        normalized = re.sub(r'\bMSB\b', 'MSB', normalized, flags=re.IGNORECASE)
        normalized = re.sub(r'\bPage\b', 'Page', normalized, flags=re.IGNORECASE)
        
        return normalized
    
    def get_page(self, property_name: str) -> str:
        """Map property to page using normalized name for robust matching"""
        normalized = self.normalize_name(property_name)
        if normalized in self.property_to_page:
            return self.property_to_page[normalized]
        raise DataValidationError(
            f"Property '{property_name}' not found in mapping file. "
            f"All properties must have page mappings."
        )
        
    def get_voiro_name(self, property_name: str) -> str:
        """Map property to its Voiro Property Name"""
        normalized = self.normalize_name(property_name)
        if normalized in self.property_to_voiro:
            return self.property_to_voiro[normalized]
        return property_name  # Return original if no mapping found


class BUAllocationParser:
    """Parses and validates BU allocation strings"""
    
    @staticmethod
    def parse(allocation_text, property_name: str) -> List[Tuple[str, int]]:
        """Parse BU allocation text into list of (BU_name, percentage) tuples"""
        if pd.isna(allocation_text) or str(allocation_text).strip() == '':
            raise DataValidationError(
                f"REQUIRED: BU allocation missing for property '{property_name}'"
            )
        
        allocation_str = str(allocation_text).strip()
        
        # Handle percentage-based allocations
        if '%' in allocation_str:
            return BUAllocationParser._parse_percentage_allocation(
                allocation_str, property_name
            )
        
        # Handle multiple BUs without percentages - reject
        if ',' in allocation_str or ';' in allocation_str:
            parts = [p.strip() for p in re.split(r'[,;]', allocation_str) if p.strip()]
            raise DataValidationError(
                f"REQUIRED: Multiple BUs found for '{property_name}' without percentages: {parts}. "
                f"Please provide explicit percentages (e.g., '50% BU1, 50% BU2')"
            )
        
        # Single allocation without percentage - assume 100%
        return [(allocation_str, 100)]
    
    @staticmethod
    def _parse_percentage_allocation(allocation_str: str, 
                                     property_name: str) -> List[Tuple[str, int]]:
        """Parse percentage-based allocation string"""
        parts = re.split(r'[;,]', allocation_str)
        allocations = []
        
        for part in parts:
            part = part.strip()
            pct_match = re.search(r'(\d+)%\s*([^,;%]+)', part)
            
            if pct_match:
                percentage = int(pct_match.group(1))
                bu_name = pct_match.group(2).strip()
                
                if not bu_name:
                    raise DataValidationError(
                        f"REQUIRED: BU name missing in allocation '{part}' "
                        f"for property '{property_name}'"
                    )
                
                allocations.append((bu_name, percentage))
            elif part and not part.isdigit():
                allocations.append((part, 0))
        
        # Validate percentages
        if allocations:
            total_pct = sum(pct for _, pct in allocations if pct > 0)
            zero_pct_items = [bu for bu, pct in allocations if pct == 0]
            
            if total_pct == 0 and zero_pct_items:
                raise DataValidationError(
                    f"REQUIRED: BU allocation percentages missing for '{property_name}'. "
                    f"Found BU names without percentages: {zero_pct_items}"
                )
            
            if total_pct != 100:
                raise DataValidationError(
                    f"REQUIRED: BU allocation percentages must sum to 100% "
                    f"for '{property_name}'. Current total: {total_pct}%"
                )
        
        return allocations


class SectionExtractor:
    """Extracts different sections from the input data"""
    
    SECTION_KEYWORDS = {
        'impressions': ['impressions', 'impression'],
        'rate': ['rate', 'rate card'],
        'revenue': ['revenue'],
        'bu_allocation': ['bu', 'allocation', 'business unit'],
        'slots': ['slot', 'no of slot', 'no. of slot', 'number of slot', 'slots'],
        'pricing_type': ['cpd', 'cpm', 'price', 'pricing']
    }
    
    @staticmethod
    def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
        """Remove empty rows and columns"""
        df = df.dropna(how='all').dropna(how='all', axis=1).reset_index(drop=True)
        if df.empty:
            raise DataValidationError("Input data is empty after cleaning")
        return df
    
    @staticmethod
    def identify_sections(df: pd.DataFrame) -> Tuple[Dict[str, pd.DataFrame], pd.DataFrame]:
        """Identify different sections in the dataframe"""
        sections = {}
        
        print(f"Processing {len(df)} rows for section detection...")
        
        for idx, row in df.iterrows():
            row_values = [str(cell).strip().lower() for cell in row if not pd.isna(cell)]
            if not row_values:
                continue
            
            row_str = " ".join(row_values)
            
            # Detect section
            for section, keywords in SectionExtractor.SECTION_KEYWORDS.items():
                if any(keyword in row_str for keyword in keywords):
                    sections[section] = pd.DataFrame([row])
                    print(f"Detected '{section}' section at row {idx}")
                    break
        
        print(f"Identified sections: {list(sections.keys())}")
        return sections, df
    
    @staticmethod
    def extract_property_columns(df: pd.DataFrame) -> List[str]:
        """Identify property columns (excluding date, event, etc.)"""
        excluded = {'date', 'event', 'days', 'day', 'time', 'timestamp'}
        
        property_cols = []
        for col in df.columns:
            col_normalized = PropertyMapper.normalize_name(col)
            if col_normalized.lower() not in excluded and not pd.isna(col):
                property_cols.append(col)
        
        if not property_cols:
            raise DataValidationError("No property columns found in input data")
        
        print(f"\nProperty columns: {property_cols}")
        return property_cols
    
    @staticmethod
    def extract_slots(sections: Dict[str, pd.DataFrame], 
                     property_columns: List[str]) -> Dict[str, int]:
        """Extract slot information for each property"""
        if 'slots' not in sections:
            raise DataValidationError(
                "REQUIRED: Slots section not found. Cannot proceed without slot information."
            )
        
        slots_data = {}
        slot_section = sections['slots']
        
        for idx, row in slot_section.iterrows():
            for prop in property_columns:
                if prop in row.index and not pd.isna(row[prop]):
                    slot_value = row[prop]
                    
                    # Skip header keywords
                    if isinstance(slot_value, str) and \
                       any(kw in slot_value.lower() for kw in ['slot', 'slots']):
                        continue
                    
                    try:
                        # Parse slot count
                        if isinstance(slot_value, (int, float)):
                            slot_count = int(slot_value)
                        else:
                            cleaned = re.sub(r'[^\d.]', '', str(slot_value).strip())
                            if not cleaned or cleaned == '.':
                                raise ValueError(f"Invalid slot value: {slot_value}")
                            slot_count = int(float(cleaned))
                        
                        if slot_count <= 0:
                            raise DataValidationError(
                                f"REQUIRED: Slot count for '{prop}' must be > 0. Found: {slot_count}"
                            )
                        
                        slots_data[prop] = slot_count
                        print(f"  {prop}: {slot_count} slots")
                        
                    except (ValueError, TypeError) as e:
                        raise DataValidationError(
                            f"REQUIRED: Error parsing slot value for '{prop}': {e}"
                        )
        
        # Ensure all properties have slots
        missing = [p for p in property_columns if p not in slots_data]
        if missing:
            raise DataValidationError(
                f"REQUIRED: Slot information missing for properties: {missing}"
            )
        
        return slots_data
    
    @staticmethod
    def extract_metadata(sections: Dict[str, pd.DataFrame], 
                        property_columns: List[str]) -> Dict[str, Dict[str, any]]:
        """Extract metadata from sections"""
        metadata = {}
        
        for section_name, section_df in sections.items():
            if section_name in ['main_data', 'slots']:
                continue
            
            print(f"Processing {section_name} section:")
            section_data = {}
            
            for idx, row in section_df.iterrows():
                for prop in property_columns:
                    if prop in row.index and not pd.isna(row[prop]):
                        section_data[prop] = row[prop]
                        print(f"  {prop}: {row[prop]}")
            
            metadata[section_name] = section_data
        
        return metadata
    
    @staticmethod
    def find_main_data_rows(df: pd.DataFrame, 
                           sections: Dict[str, pd.DataFrame]) -> List[pd.Series]:
        """Find main data rows (before first section)"""
        first_section_idx = float('inf')
        
        if sections:
            for section_df in sections.values():
                if not section_df.empty:
                    first_idx = section_df.index[0] - 1
                    first_section_idx = min(first_section_idx, first_idx)
        
        if first_section_idx < float('inf') and first_section_idx > 0:
            main_df = df.iloc[:first_section_idx]
        else:
            main_df = df.iloc[:3]
        
        main_rows = [row for _, row in main_df.iterrows() if not row.isna().all()]
        
        if not main_rows:
            raise DataValidationError("REQUIRED: No main data rows found")
        
        return main_rows


class DataProcessor:
    """Main data processing orchestrator"""
    
    DATE_FORMATS = ['%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y']
    
    def __init__(self, config: ProcessingConfig):
        self.config = config
        self.calendar_mgr = None
        self.property_mapper = PropertyMapper(config.mapping_file)
        self.output_rows = []
    
    def process(self) -> pd.DataFrame:
        """Main processing pipeline"""
        print("=" * 80)
        print("Starting Data Processing Pipeline")
        print("=" * 80)
        
        # Load input data
        df = self._load_input_data()
        
        # Initialize calendar manager
        input_dir = os.path.dirname(self.config.input_file) or '.'
        self.calendar_mgr = CalendarManager(input_dir)
        self.calendar_mgr.load_calendar()
        
        # Load property mappings
        self.property_mapper.load_mappings()
        
        # Clean and identify sections
        sections, cleaned_df = SectionExtractor.identify_sections(
            SectionExtractor.clean_dataframe(df)
        )
        
        # Extract property columns
        property_columns = SectionExtractor.extract_property_columns(cleaned_df)
        
        # Extract slots and metadata
        slots_data = SectionExtractor.extract_slots(sections, property_columns)
        metadata = SectionExtractor.extract_metadata(sections, property_columns)
        
        # Validate required sections
        self._validate_required_sections(sections, metadata, property_columns)
        
        # Find and process main data rows
        main_rows = SectionExtractor.find_main_data_rows(cleaned_df, sections)
        self._process_main_data(main_rows, property_columns, slots_data, metadata)
        
        # Create output dataframe
        output_df = self._create_output_dataframe()
        
        # Validate and save
        self._validate_allocation_vs_supply(output_df)
        self._save_output(output_df)
        
        print("\n" + "=" * 80)
        print("Processing Complete!")
        print("=" * 80)
        
        return output_df
    
    def _load_input_data(self) -> pd.DataFrame:
        """Load and validate input CSV file"""
        try:
            df = pd.read_csv(self.config.input_file)
            if df.empty:
                raise DataValidationError(f"Input file is empty: {self.config.input_file}")
            
            print(f"✓ Loaded {len(df)} rows and {len(df.columns)} columns")
            return df
            
        except FileNotFoundError:
            raise DataValidationError(f"Input file not found: {self.config.input_file}")
        except Exception as e:
            raise DataValidationError(f"Error loading input file: {e}")
    
    def _validate_required_sections(self, sections: Dict, metadata: Dict, 
                                   property_columns: List[str]):
        """Validate that all required sections exist"""
        if 'bu_allocation' not in sections:
            raise DataValidationError("REQUIRED: BU allocation section not found")
        
        if 'rate' not in metadata:
            raise DataValidationError("REQUIRED: Rate section not found")
    
    def _process_main_data(self, main_rows: List[pd.Series], 
                          property_columns: List[str],
                          slots_data: Dict[str, int], 
                          metadata: Dict[str, Dict]):
        """Process main data rows and generate output rows"""
        for row in main_rows:
            date_val = self._parse_date(row)
            event_val = self._get_event(row, date_val)
            
            for prop in property_columns:
                if prop in row.index and not pd.isna(row[prop]):
                    self._process_property(
                        prop, row[prop], date_val, event_val,
                        slots_data, metadata
                    )
    
    def _parse_date(self, row: pd.Series) -> datetime.date:
        """Parse date from row"""
        if 'Date' not in row.index or pd.isna(row['Date']):
            raise DataValidationError("REQUIRED: Date column missing or empty")
        
        date_str = str(row['Date']).strip()
        
        for fmt in self.DATE_FORMATS:
            try:
                return datetime.strptime(date_str, fmt).date()
            except ValueError:
                continue
        
        # Fallback to pandas
        try:
            return pd.to_datetime(date_str).date()
        except:
            raise DataValidationError(
                f"REQUIRED: Invalid date format '{date_str}'. "
                f"Expected: DD/MM/YYYY, YYYY-MM-DD, or DD-MM-YYYY"
            )
    
    def _get_event(self, row: pd.Series, date_val: datetime.date) -> str:
        """Get event from row or calendar"""
        original_event = "No Event"
        
        if 'Event' in row.index and not pd.isna(row['Event']):
            event_str = str(row['Event']).strip()
            if event_str:
                original_event = event_str
        
        return self.calendar_mgr.get_event(date_val, original_event)
    
    def _process_property(self, prop: str, impressions_raw, 
                         date_val: datetime.date, event_val: str,
                         slots_data: Dict[str, int], metadata: Dict[str, Dict]):
        """Process a single property and generate output rows"""
        # Validate impressions
        try:
            impressions = float(impressions_raw)
            if impressions <= 0:
                raise DataValidationError(
                    f"REQUIRED: Impressions for '{prop}' must be > 0. Found: {impressions}"
                )
        except:
            raise DataValidationError(
                f"REQUIRED: Invalid impressions value for '{prop}': {impressions_raw}"
            )
        
        # Get and validate rate
        if prop not in metadata['rate']:
            raise DataValidationError(f"REQUIRED: Rate missing for property '{prop}'")
        
        try:
            rate_input = float(metadata['rate'][prop])
            if rate_input <= 0:
                raise DataValidationError(
                    f"REQUIRED: Rate for '{prop}' must be > 0. Found: {rate_input}"
                )
        except:
            raise DataValidationError(
                f"REQUIRED: Invalid rate value for '{prop}': {metadata['rate'][prop]}"
            )
        
        # Get BU allocation
        if prop not in metadata['bu_allocation']:
            raise DataValidationError(f"REQUIRED: BU allocation missing for '{prop}'")
        
        bu_allocations = BUAllocationParser.parse(
            metadata['bu_allocation'][prop], prop
        )
        
        # Get slots and validate
        slots = slots_data[prop]
        
        if slots == 1 and len(bu_allocations) > 1:
            bu_names = [bu for bu, _ in bu_allocations]
            raise DataValidationError(
                f"CONFLICT: Property '{prop}' has 1 slot but multiple BUs: {bu_names}. "
                f"Either increase slots or consolidate to single BU."
            )
        
        # Get page mapping
        page = self.property_mapper.get_page(prop)
        
        # Calculate metrics
        impressions_per_slot = round(impressions / slots)
        calculated_rate = (impressions_per_slot * rate_input) / 1000
        
        # Generate output rows for each BU
        for bu_name, bu_percentage in bu_allocations:
            if bu_percentage > 0:
                allocation_slots = max(1, round(slots * bu_percentage / 100))
                
                # Get Voiro Property Name mapping
                voiro_name = self.property_mapper.get_voiro_name(prop)
                
                self.output_rows.append({
                    'date': date_val,
                    'event': event_val,
                    'page': page,
                    'price_type': 'CPD',
                    'property': voiro_name,  # Use Voiro Property Name instead
                    'bu': bu_name.upper(),
                    'allocation': allocation_slots,
                    'supply': int(slots),
                    'impressions': int(impressions_per_slot),
                    'rate': int(calculated_rate)
                })
    
    def _create_output_dataframe(self) -> pd.DataFrame:
        """Create output dataframe from processed rows"""
        if not self.output_rows:
            raise DataValidationError(
                "No valid output rows generated. Check input data format."
            )
        
        return pd.DataFrame(self.output_rows)
    
    def _validate_allocation_vs_supply(self, df: pd.DataFrame):
        """Validate allocation doesn't exceed supply"""
        if df.empty:
            return
        
        grouped = df.groupby(['date', 'event', 'property']).agg({
            'allocation': 'sum',
            'supply': 'first'
        }).reset_index()
        
        violations = grouped[grouped['allocation'] > grouped['supply']]
        
        if not violations.empty:
            error_details = [
                f"Date: {row['date']}, Event: {row['event']}, "
                f"Property: {row['property']} - "
                f"Allocation: {row['allocation']} exceeds Supply: {row['supply']}"
                for _, row in violations.iterrows()
            ]
            
            raise DataValidationError(
                "ALLOCATION ERROR: Total allocation exceeds supply:\n" +
                "\n".join(error_details) +
                "\n\nAdjust BU percentages or increase slot count."
            )
        
        print("✓ Allocation vs Supply validation passed")
    
    def _save_output(self, df: pd.DataFrame):
        """Save output dataframe to CSV"""
        if self.config.output_file:
            df.to_csv(self.config.output_file, index=False)
            print(f"✓ Output saved to: {self.config.output_file}")


def main():
    """Main entry point"""
    try:
        # Configure processing with paths relative to script location
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        config = ProcessingConfig(
            input_file="category.csv",
            output_file=os.path.join(base_dir, "data", "output", "category.csv"),
            mapping_file="property.csv",
            folder_dir=os.path.join(base_dir, "data", "extract_data", "formatted")
        )
        
        # Process data
        processor = DataProcessor(config)
        result_df = processor.process()
        
        # Display results
        print("\n" + "=" * 80)
        print("Sample Output:")
        print("=" * 80)
        print(result_df.head(10))
        
        print("\n" + "=" * 80)
        print("Event Summary:")
        print("=" * 80)
        print(result_df['event'].value_counts())
        
    except DataValidationError as e:
        print(f"\n{'!' * 80}")
        print(f"DATA VALIDATION ERROR: {e}")
        print('!' * 80)
    except Exception as e:
        print(f"\n{'!' * 80}")
        print(f"UNEXPECTED ERROR: {e}")
        print('!' * 80)
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()