import pandas as pd
import numpy as np
import warnings
import re
import os
from datetime import datetime
warnings.filterwarnings("ignore")

class DataValidationError(Exception):
    """Custom exception for data validation errors"""
    pass

def find_calendar_file(input_file_dir=None):
    """Find calendar.csv file in the same directory as input file or specified directory"""
    if input_file_dir is None:
        # Look in current directory
        calendar_file = 'calendar.csv'
    else:
        calendar_file = os.path.join(input_file_dir, 'calendar.csv')
    
    if os.path.exists(calendar_file):
        return calendar_file
    return None

def read_calendar_data(file_path: str):
    try:
        df_calendar = pd.read_csv(file_path)
        print(f"Calendar CSV columns: {df_calendar.columns.tolist()}")
        
        date_col = None
        event_col = None
        
        for col in df_calendar.columns:
            col_lower = col.lower().strip()
            if col_lower in ['date', 'dates', 'day', 'calendar_date']:
                date_col = col
                break
        
        for col in df_calendar.columns:
            col_lower = col.lower().strip()
            if col_lower in ['event', 'events', 'event_name', 'festival', 'occasion']:
                event_col = col
                break
        if not date_col and len(df_calendar.columns) >= 1:
            date_col = df_calendar.columns[0]
            print(f"Using first column as date column: {date_col}")
        
        if not event_col and len(df_calendar.columns) >= 2:
            event_col = df_calendar.columns[1]
            print(f"Using second column as event column: {event_col}")
        
        if not date_col or not event_col:
            print(f"Could not identify date and event columns in calendar.csv")
            return {}
        
        print(f"Using date column: '{date_col}', event column: '{event_col}'")
        
        date_event_mapping = {}
        for _, row in df_calendar.iterrows():
            date_value = row[date_col]
            event_value = row[event_col]
            
            if pd.notna(date_value) and pd.notna(event_value):
                # Try to normalize date format for better matching
                date_str = str(date_value).strip()
                event_str = str(event_value).strip()
                
                # Store multiple date formats for better matching
                date_event_mapping[date_str] = event_str
                
                # Try to parse date and add formatted versions
                try:
                    # Try different date formats
                    for fmt in ['%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d', '%d-%m-%Y', '%m-%d-%Y']:
                        try:
                            parsed_date = datetime.strptime(date_str, fmt)
                            # Add different formats for the same date
                            date_event_mapping[parsed_date.strftime('%Y-%m-%d')] = event_str
                            date_event_mapping[parsed_date.strftime('%m/%d/%Y')] = event_str
                            date_event_mapping[parsed_date.strftime('%d/%m/%Y')] = event_str
                            date_event_mapping[parsed_date.strftime('%d-%m-%Y')] = event_str
                            date_event_mapping[parsed_date.strftime('%m-%d-%Y')] = event_str
                            break
                        except ValueError:
                            continue
                except:
                    pass  # If date parsing fails, just use original string
        
        print(f"Created {len(date_event_mapping)} date-event mappings")
        return date_event_mapping
        
    except Exception as e:
        print(f"Warning: Error reading calendar data: {str(e)}")
        return {}

def get_event_from_calendar_or_fallback(date_val, original_event, date_event_mapping):
    """
    Get event from calendar mapping with fallback to original event
    """
    if not date_event_mapping:
        return original_event
    
    # Convert date to different string formats for matching
    date_formats_to_try = []
    
    if isinstance(date_val, datetime):
        date_obj = date_val
    elif hasattr(date_val, 'date'):  # datetime.date object
        date_obj = datetime.combine(date_val, datetime.min.time())
    else:
        # Try to parse string date
        try:
            date_str = str(date_val).strip()
            for fmt in ['%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d', '%d-%m-%Y', '%m-%d-%Y']:
                try:
                    date_obj = datetime.strptime(date_str, fmt)
                    break
                except ValueError:
                    continue
            else:
                # If parsing fails, return original event
                return original_event
        except:
            return original_event
    
    # Generate different date string formats to try
    date_formats_to_try = [
        str(date_val).strip(),  # Original format
        date_obj.strftime('%Y-%m-%d'),
        date_obj.strftime('%m/%d/%Y'),
        date_obj.strftime('%d/%m/%Y'),
        date_obj.strftime('%d-%m-%Y'),
        date_obj.strftime('%m-%d-%Y'),
    ]
    
    # Try to find event in calendar mapping
    for date_format in date_formats_to_try:
        if date_format in date_event_mapping:
            calendar_event = date_event_mapping[date_format]
            print(f"Found calendar event for date {date_val}: {calendar_event}")
            return calendar_event
    
    # If no calendar event found, use original event
    print(f"No calendar event found for date {date_val}, using original event: {original_event}")
    return original_event

def load_property_mapping(mapping_file_path="propertymappingvoiro.csv"):
    """
    Load property-to-page mapping.
    Matches input property name against both 'Property Name' and 'Voiro Property Name'.
    Maps to 'page' column value.
    """
    try:
        mapping_df = pd.read_csv(mapping_file_path)
        # Ensure required columns exist
        required_cols = ['Property Name', 'Voiro Property Names', 'Page']
        for col in required_cols:
            if col not in mapping_df.columns:
                raise DataValidationError(f"Property mapping file missing required column: '{col}'")

        mapping_dict = {}
        for _, row in mapping_df.iterrows():
            page_val = str(row['Page']).strip().upper()
            # Map both Property Name and Voiro Property Name to page
            for col in ['Property Name', 'Voiro Property Names']:
                prop_name = str(row[col]).strip()
                if prop_name and prop_name != 'nan':
                    mapping_dict[prop_name] = page_val
        if not mapping_dict:
            raise DataValidationError(f"No valid property mappings found in {mapping_file_path}")
        print(f"Loaded {len(mapping_dict)} property-to-page mappings from {mapping_file_path}")
        return mapping_dict

    except FileNotFoundError:
        raise DataValidationError(f"Property mapping file '{mapping_file_path}' not found")
    except Exception as e:
        raise DataValidationError(f"Error loading property mapping file '{mapping_file_path}': {e}")

def extract_property_columns(df):
    """
    Dynamically identify property columns (those that aren't Date, Event, Days, etc.)
    """
    # Common non-property column names
    excluded_columns = {'date', 'event', 'days', 'day', 'time', 'timestamp'}
    
    property_columns = []
    for col in df.columns:
        col_clean = str(col).strip().lower()
        if col_clean not in excluded_columns and not pd.isna(col):
            property_columns.append(col)
    
    if not property_columns:
        raise DataValidationError("No property columns found in the input data")
    return property_columns

def clean_and_identify_sections(df):
    """
    Clean the DataFrame and identify different sections dynamically.
    """
    # Remove completely empty rows and columns
    df = df.dropna(how='all').dropna(how='all', axis=1).reset_index(drop=True)
    if df.empty:
        raise DataValidationError("Input data is empty after removing null rows and columns")
    sections = {}
    # Keywords mapping to section names
    keyword_map = {
        'impressions': ['impressions', 'impression'],
        'rate': ['rate', 'rate card'],
        'revenue': ['revenue'],
        'bu_allocation': ['bu', 'allocation', 'business unit'],
        'slots': ['slot', 'no of slot', 'no. of slot', 'number of slot', 'slots'],
        'pricing_type': ['cpd', 'cpm', 'price', 'pricing']
    }
    print(f"Processing {len(df)} rows for section detection...")
    for idx, row in df.iterrows():
        # Combine all non-null cell values in the row into a single string
        row_str_values = [str(cell).strip().lower() for cell in row if not pd.isna(cell)]
        if not row_str_values:
            continue

        row_str_joined = " ".join(row_str_values)
        print(f"Row {idx}: {row_str_joined[:100]}...")

        # Detect if this row contains a section keyword
        detected_section = None
        for section, keywords in keyword_map.items():
            if any(keyword in row_str_joined for keyword in keywords):
                detected_section = section
                print(f"Detected section '{detected_section}' at row {idx}")
                break

        if detected_section:
            sections[detected_section] = pd.DataFrame([row])
            print(f"Stored section '{detected_section}' data from row {idx}")

    print(f"Final sections identified: {list(sections.keys())}")
    return sections, df

def extract_slots_data(sections, property_columns):
    if 'slots' not in sections:
        raise DataValidationError("REQUIRED: Slots section not found in input data. Cannot proceed without slot information for each property.")
    
    slot_section = sections['slots']
    print(f"Processing slots section with {len(slot_section)} rows...")
    
    slots_data = {}
    
    # Process the slot row
    for idx, row in slot_section.iterrows():
        print(f"Processing slot row {idx}:")
        
        # Check each property column for slot values
        for prop in property_columns:
            if prop in row.index and not pd.isna(row[prop]):
                slot_value_raw = row[prop]
                print(f"  {prop}: raw value = '{slot_value_raw}'")
                
                try:
                    # Handle different formats
                    if isinstance(slot_value_raw, (int, float)):
                        slot_count = int(slot_value_raw)
                    else:
                        # Convert string to number
                        slot_value_str = str(slot_value_raw).strip()
                        
                        # Skip if this looks like the header keyword
                        if any(keyword in slot_value_str.lower() for keyword in ['slot', 'slots']):
                            print(f"  {prop}: skipping header keyword")
                            continue
                        
                        # Remove any non-numeric characters except decimal points
                        slot_value_clean = re.sub(r'[^\d.]', '', slot_value_str)
                        
                        if not slot_value_clean or slot_value_clean == '.':
                            raise DataValidationError(f"REQUIRED: Invalid slot value '{slot_value_raw}' for property '{prop}'. Must be a valid number.")
                        
                        slot_count = int(float(slot_value_clean))
                    
                    if slot_count <= 0:
                        raise DataValidationError(f"REQUIRED: Slot count for property '{prop}' must be greater than 0. Found: {slot_count}")
                    
                    slots_data[prop] = slot_count
                    print(f"  {prop}: extracted slot count = {slot_count}")
                        
                except (ValueError, TypeError) as e:
                    raise DataValidationError(f"REQUIRED: Error parsing slot value for property '{prop}': {e}")
    
    # Ensure all properties have slot data
    missing_slots = [prop for prop in property_columns if prop not in slots_data]
    if missing_slots:
        raise DataValidationError(f"REQUIRED: Slot information missing for properties: {missing_slots}")
    
    print(f"Final slots mapping: {slots_data}")
    return slots_data

def parse_bu_allocation(allocation_text, property_name):
    if pd.isna(allocation_text) or allocation_text == '' or str(allocation_text).strip() == '':
        raise DataValidationError(f"REQUIRED: BU allocation missing for property '{property_name}'")
    
    allocation_str = str(allocation_text).strip()
    
    # Handle percentage-based allocations
    if '%' in allocation_str:
        # Extract percentages and corresponding BUs
        parts = re.split(r'[;,]', allocation_str)
        allocations = []
        
        for part in parts:
            part = part.strip()
            # Look for percentage pattern
            pct_match = re.search(r'(\d+)%\s*([^,;%]+)', part)
            if pct_match:
                percentage = int(pct_match.group(1))
                bu_name = pct_match.group(2).strip()
                if not bu_name:
                    raise DataValidationError(f"REQUIRED: BU name missing in allocation '{part}' for property '{property_name}'")
                allocations.append((bu_name, percentage))
            else:
                # Look for BU names without percentages
                if part and not part.isdigit():
                    allocations.append((part, 0))
        
        # Validate percentages
        if allocations:
            total_pct = sum(alloc[1] for alloc in allocations if alloc[1] > 0)
            zero_pct_count = sum(1 for alloc in allocations if alloc[1] == 0)
            
            if total_pct == 0 and zero_pct_count > 0:
                raise DataValidationError(f"REQUIRED: BU allocation percentages missing for property '{property_name}'. Found BU names without percentages: {[alloc[0] for alloc in allocations if alloc[1] == 0]}")
            
            if total_pct != 100:
                raise DataValidationError(f"REQUIRED: BU allocation percentages must sum to 100% for property '{property_name}'. Current total: {total_pct}%")
            
            return allocations
        
    # Handle simple text allocations - reject without explicit percentages
    if ',' in allocation_str or ';' in allocation_str:
        parts = [part.strip() for part in re.split(r'[,;]', allocation_str) if part.strip()]
        raise DataValidationError(f"REQUIRED: Multiple BUs found for property '{property_name}' but no percentages specified: {parts}. Please provide explicit percentages (e.g., '50% BU1, 50% BU2')")
    
    # Single allocation without percentage - assume 100%
    return [(allocation_str, 100)]

def map_property_to_page(property_name, property_mapping):
    """
    Map property to page. Throws error if mapping not found.
    """
    if property_name not in property_mapping:
        raise DataValidationError(f"REQUIRED: Property '{property_name}' not found in mapping file. All properties must have page mappings.")
    return property_mapping[property_name]

def extract_metadata_from_sections(sections, property_columns):
    """
    Extract metadata (rate, BU allocation, etc.) from sections.
    """
    metadata = {}
    
    for section_name, section_df in sections.items():
        if section_name in ['main_data', 'slots']:  # Skip main_data and slots (handled separately)
            continue
            
        print(f"Processing {section_name} section:")
        print(section_df.to_string())
        
        section_data = {}
        # Process each row in the section
        for idx, row in section_df.iterrows():
            for prop in property_columns:
                if prop in row.index and not pd.isna(row[prop]):
                    section_data[prop] = row[prop]
                    print(f"  {prop}: {row[prop]}")
                    
        metadata[section_name] = section_data
        print(f"Extracted {section_name} metadata: {section_data}")
    
    return metadata

def validate_allocation_vs_supply(output_df):
    """
    Validate that per-date, per-event, per-property allocation does not exceed supply.
    """
    if output_df.empty:
        return
    
    # Group by date, event, and property to check allocation vs supply
    grouped = output_df.groupby(['date', 'event', 'property']).agg({
        'allocation': 'sum',
        'supply': 'first'  # Supply should be same for all rows of same property
    }).reset_index()
    
    # Check for violations
    violations = grouped[grouped['allocation'] > grouped['supply']]
    
    if not violations.empty:
        error_details = []
        for _, row in violations.iterrows():
            error_details.append(
                f"Date: {row['date']}, Event: {row['event']}, Property: {row['property']} - "
                f"Total Allocation: {row['allocation']} exceeds Supply: {row['supply']}"
            )
        
        error_message = (
            f"ALLOCATION ERROR: Total allocation exceeds supply for the following combinations:\n" +
            "\n".join(error_details) +
            "\n\nPlease adjust BU allocation percentages or increase slot count for these properties."
        )
        raise DataValidationError(error_message)
    
    print("✓ Allocation vs Supply validation passed - all allocations are within supply limits")

def find_main_data_rows(df, sections):
    """
    Find the main data rows (usually the first few rows with actual data).
    """
    # If we have identified sections, main data is likely before the first section
    if sections:
        # Find the first section start index
        first_section_idx = float('inf')
        for section_name, section_df in sections.items():
            if not section_df.empty:
                first_idx = section_df.index[0] - 1  # Section header is one row before
                first_section_idx = min(first_section_idx, first_idx)
        
        if first_section_idx < float('inf') and first_section_idx > 0:
            main_data_df = df.iloc[:first_section_idx]
        else:
            main_data_df = df.iloc[:3]  # Fallback to first 3 rows
    else:
        main_data_df = df.iloc[:3]  # Default to first 3 rows
    
    # Filter out empty rows
    main_data_rows = []
    for idx, row in main_data_df.iterrows():
        # Check if the row has any non-null values
        if not row.isna().all():
            main_data_rows.append(row)
    
    if not main_data_rows:
        raise DataValidationError("REQUIRED: No main data rows found in input file")
    
    return main_data_rows

# def process_input_to_output(input_file_path, output_file_path=None, mapping_file_path="property.csv"):
#     print("Loading input data...")
def process_input_to_output(input_file_path, output_file_path=None, mapping_file_path="property.csv", folder_dir=None):
    # If folder_dir is given, prefix all file paths
    if folder_dir:
        input_file_path = os.path.join(folder_dir, input_file_path)
        if output_file_path:
            output_file_path = os.path.join(folder_dir, output_file_path)
        mapping_file_path = os.path.join(folder_dir, mapping_file_path)

    print("Loading input data...")
    
    try:
        # Load the input file
        df = pd.read_csv(input_file_path)
        if df.empty:
            raise DataValidationError(f"Input file '{input_file_path}' is empty")
            
        print(f"Loaded {len(df)} rows and {len(df.columns)} columns")
        print("Input data preview:")
        print(df.head())
        
    except FileNotFoundError:
        raise DataValidationError(f"Input file '{input_file_path}' not found")
    except Exception as e:
        raise DataValidationError(f"Error loading input file '{input_file_path}': {e}")
    
    # Load calendar data for event mapping
    input_file_dir = os.path.dirname(input_file_path) if os.path.dirname(input_file_path) else '.'
    calendar_file_path = find_calendar_file(input_file_dir)
    date_event_mapping = {}
    
    if calendar_file_path:
        print(f"Found calendar file: {calendar_file_path}")
        date_event_mapping = read_calendar_data(calendar_file_path)
        if date_event_mapping:
            print(f"✓ Successfully loaded {len(date_event_mapping)} date-event mappings from calendar.csv")
            print("Events will be mapped from calendar.csv with fallback to input file")
        else:
            print("! No date-event mappings found in calendar.csv")
            print("Events will be taken from input file")
    else:
        print("! calendar.csv not found in input file directory")
        print("Events will be taken from input file")
    
    # Load property mapping
    property_mapping = load_property_mapping(mapping_file_path)
    
    # Clean and identify sections
    sections, cleaned_df = clean_and_identify_sections(df)
    print(f"Identified sections: {list(sections.keys())}")
    
    # Get property columns
    property_columns = extract_property_columns(cleaned_df)
    print(f"Found property columns: {property_columns}")
    
    # Extract slots data - will throw error if missing
    slots_data = extract_slots_data(sections, property_columns)
    print(f"Final extracted slots data: {slots_data}")
    
    # Extract metadata
    metadata = extract_metadata_from_sections(sections, property_columns)
    
    # Validate required sections
    if 'bu_allocation' not in sections:
        raise DataValidationError("REQUIRED: BU allocation section not found in input data")
    
    # Find main data rows
    main_data_rows = find_main_data_rows(cleaned_df, sections)
    print(f"Found {len(main_data_rows)} main data rows")
    
    output_rows = []
    date_val = None
    event_val = None
    
    for row in main_data_rows:
        # Date extraction - require date
        # if 'Date' in row.index and not pd.isna(row['Date']):
        #     date_str = str(row['Date'])
        #     try:
        #         if '/' in date_str:
        #             date_val = datetime.strptime(date_str, '%d/%m/%Y').date()
        #         elif '-' in date_str:
        #             date_val = datetime.strptime(date_str, '%d-%m-%Y').date()
        #         else:
        #             date_val = pd.to_datetime(date_str).date()
        #     except Exception as e:
        #         raise DataValidationError(f"REQUIRED: Invalid date format '{date_str}'. Expected formats: DD/MM/YYYY or DD-MM-YYYY")
        # else:
        #     raise DataValidationError("REQUIRED: Date column missing or empty in main data")
        # Date extraction - require date
        if 'Date' in row.index and not pd.isna(row['Date']):
            date_str = str(row['Date']).strip()
            try:
                if '/' in date_str:
                    date_val = datetime.strptime(date_str, '%d/%m/%Y').date()
                elif '-' in date_str:
                    # Try yyyy-mm-dd first, else fallback to dd-mm-yyyy
                    try:
                        date_val = datetime.strptime(date_str, '%Y-%m-%d').date()
                    except ValueError:
                        date_val = datetime.strptime(date_str, '%d-%m-%Y').date()
                else:
                    date_val = pd.to_datetime(date_str).date()
            except Exception as e:
                raise DataValidationError(
                    f"REQUIRED: Invalid date format '{date_str}'. Expected formats: DD/MM/YYYY, DD-MM-YYYY, or YYYY-MM-DD"
                )
        else:
            raise DataValidationError("REQUIRED: Date column missing or empty in main data")

        
        # Event extraction - with calendar mapping
        original_event = None
        if 'Event' in row.index and not pd.isna(row['Event']):
            original_event = str(row['Event']).strip()
            if not original_event:
                original_event = "No Event"
        else:
            original_event = "No Event"
        
        # Get event from calendar mapping or use original
        event_val = get_event_from_calendar_or_fallback(date_val, original_event, date_event_mapping)
        
        for prop in property_columns:
            if prop in row.index and not pd.isna(row[prop]):
                try:
                    impressions_val = float(row[prop])
                    if impressions_val <= 0:
                        raise DataValidationError(f"REQUIRED: Impressions value for property '{prop}' must be greater than 0. Found: {impressions_val}")
                except Exception as e:
                    raise DataValidationError(f"REQUIRED: Invalid impressions value for property '{prop}': {row[prop]}")
                
                # Rate - calculate as (impressions_per_slot * rate_from_input) / 1000
                if 'rate' not in metadata:
                    raise DataValidationError(f"REQUIRED: Rate section not found in input data")
                
                if prop not in metadata['rate']:
                    raise DataValidationError(f"REQUIRED: Rate missing for property '{prop}' in rate section")
                
                rate_from_input = metadata['rate'][prop]
                try:
                    rate_from_input = float(rate_from_input)
                    if rate_from_input <= 0:
                        raise DataValidationError(f"REQUIRED: Rate for property '{prop}' must be greater than 0. Found: {rate_from_input}")
                except Exception as e:
                    raise DataValidationError(f"REQUIRED: Invalid rate value for property '{prop}': {rate_from_input}")
                
                # BU allocation - must exist for each property
                if prop not in metadata.get('bu_allocation', {}):
                    raise DataValidationError(f"REQUIRED: BU allocation missing for property '{prop}'")
                
                bu_allocation_text = metadata['bu_allocation'][prop]
                
                # Slots
                slots_val = slots_data[prop]  # Already validated in extract_slots_data
                
                # Parse BU allocation - will throw error if invalid
                bu_allocations = parse_bu_allocation(bu_allocation_text, prop)
                
                # Validation: multiple BU + 1 slot → error
                if slots_val == 1 and len(bu_allocations) > 1:
                    raise DataValidationError(
                        f"CONFLICT: Property '{prop}' has 1 slot but multiple BUs: {[bu[0] for bu in bu_allocations]}. "
                        f"Either increase slots or consolidate to single BU."
                    )
                
                # Page mapping - will throw error if not found
                page_val = map_property_to_page(prop, property_mapping)
                
                # Per-slot impressions
                impressions_per_slot = round(impressions_val / slots_val)
                
                # Calculate final rate as (impressions_per_slot * rate_from_input) / 1000
                calculated_rate = (impressions_per_slot * rate_from_input) / 1000
                
                # Create rows
                for bu_name, bu_percentage in bu_allocations:
                    if bu_percentage > 0:
                        allocation_slots = max(1, round(slots_val * bu_percentage / 100))
                        output_row = {
                            'date': date_val,
                            'event': event_val,  # Now using calendar-mapped event
                            'page': page_val,
                            'price_type': 'CPD',
                            'property': prop,
                            'bu': bu_name.upper(),
                            'allocation': allocation_slots,
                            'supply': int(slots_val),
                            'impressions': int(impressions_per_slot),
                            'rate': int(calculated_rate)
                        }
                        output_rows.append(output_row)
    
    if not output_rows:
        raise DataValidationError("No valid output rows generated. Please check input data format and completeness.")
    
    # Build output DataFrame
    output_df = pd.DataFrame(output_rows)
    
    # Validate allocation vs supply per date-event-property combination
    validate_allocation_vs_supply(output_df)
    
    if output_file_path:
        output_df.to_csv(output_file_path, index=False)
        print(f"Output saved to: {output_file_path}")
    
    return output_df

if __name__ == "__main__":
    try:
        folder_dir = r"C:\voiro-f\impstad\data\extract_data\formatted"  # change this
        result_df = process_input_to_output(
            input_file_path="category.csv",
            output_file_path=r"C:\voiro-f\impstad\data\output\category.csv",
            mapping_file_path="property.csv",
            folder_dir=folder_dir
        )

        print("\nSample output:")
        if not result_df.empty:
            print(result_df.head(10))
            print("\nTotal events used:")
            print(result_df['event'].value_counts())
        else:
            print("No output generated.")
    except DataValidationError as e:
        print(f"DATA VALIDATION ERROR: {e}")
    except Exception as e:
        print(f"UNEXPECTED ERROR: {e}")
        import traceback
        traceback.print_exc()
