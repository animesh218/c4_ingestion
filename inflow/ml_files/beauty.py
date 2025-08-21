import pandas as pd
import os
import logging
from typing import Dict, Tuple, List
from datetime import datetime

class BeautyReportGenerator:
    def __init__(self):
        self.logger = self._setup_logger()
        env_formatted_data_path = os.environ.get('FORMATTED_DATA_DIR')
        if env_formatted_data_path:
            # Use the environment variable path
            self.formatted_data_path = env_formatted_data_path
            # Derive base path and output path from environment variable
            self.base_path = os.path.dirname(os.path.dirname(env_formatted_data_path))
            self.output_path = os.path.join(self.base_path, "output")
        elif os.path.exists("/app"):
            # # Docker environment fallback
            # self.base_path = "/app/data"
            # self.formatted_data_path = "/app/data/extract_data/formatted"
            # self.output_path = "/app/data/output"
            self.base_path = r"C:\voiro-f\impstad\data"
            self.formatted_data_path = r"C:\voiro-f\impstad\data\extract_data\formatted"
            self.output_path = r"C:\voiro-f\impstad\data\output"
        else:
            # Windows environment fallback
            self.base_path = r"C:\voiro-f\impstad\data"
            self.formatted_data_path = r"C:\voiro-f\impstad\data\extract_data\formatted"
            self.output_path = r"C:\voiro-f\impstad\data\output"
        # Log the paths being used for debugging
        self.logger.info(f"Using formatted data path: {self.formatted_data_path}")
        self.logger.info(f"Using output path: {self.output_path}")
        # Check if formatted data path exists
        if not os.path.exists(self.formatted_data_path):
            raise FileNotFoundError(f"Formatted data folder does not exist: {self.formatted_data_path}")

    def _setup_logger(self):
        logger = logging.getLogger('BeautyReportGenerator')
        logger.setLevel(logging.INFO)  # Changed from WARNING to INFO for better debugging
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        ch.setFormatter(formatter)
        logger.addHandler(ch)
        return logger

    def find_beauty_file(self):
        """Find beauty.csv file in the formatted data folder"""
        beauty_file = os.path.join(self.formatted_data_path, 'beauty.csv')
        if not os.path.exists(beauty_file):
            raise FileNotFoundError(f"No 'beauty.csv' found at {beauty_file}")
        return beauty_file

    def find_calendar_file(self):
        """Find calendar.csv file in the formatted data folder"""
        calendar_file = os.path.join(self.formatted_data_path, 'calendar.csv')
        if not os.path.exists(calendar_file):
            raise FileNotFoundError(f"No 'calendar.csv' found at {calendar_file}")
        return calendar_file

    def normalize_date_string(self, date_str):
        """Normalize date string for better matching"""
        if not date_str:
            return None
        
        # Clean the date string
        date_str = str(date_str).strip()
        
        # Try to parse and normalize common date formats
        date_formats = [
            '%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d', 
            '%d-%m-%Y', '%m-%d-%Y', '%Y.%m.%d', '%d.%m.%Y',
            '%b %d, %Y', '%B %d, %Y', '%d %b %Y', '%d %B %Y'
        ]
        
        for fmt in date_formats:
            try:
                parsed_date = datetime.strptime(date_str, fmt)
                return parsed_date
            except ValueError:
                continue
        
        return None

    def read_calendar_data(self, file_path: str):
        """Read calendar data and create date-to-event mapping with enhanced date handling"""
        try:
            df_calendar = pd.read_csv(file_path)
            self.logger.info(f"Calendar CSV columns: {df_calendar.columns.tolist()}")
            
            # Try to identify date and event columns more flexibly
            date_col = None
            event_col = None
            
            # Look for common date column names (case insensitive)
            for col in df_calendar.columns:
                col_lower = col.lower().strip()
                if col_lower in ['date', 'dates', 'day', 'calendar_date', 'dt']:
                    date_col = col
                    break
            
            # Look for common event column names (case insensitive)
            for col in df_calendar.columns:
                col_lower = col.lower().strip()
                if col_lower in ['event', 'events', 'event_name', 'festival', 'occasion', 'description']:
                    event_col = col
                    break
            
            # If not found, try first two columns as fallback
            if not date_col and len(df_calendar.columns) >= 1:
                date_col = df_calendar.columns[0]
                self.logger.info(f"Using first column as date column: {date_col}")
            
            if not event_col and len(df_calendar.columns) >= 2:
                event_col = df_calendar.columns[1]
                self.logger.info(f"Using second column as event column: {event_col}")
            
            if not date_col or not event_col:
                self.logger.warning(f"Could not identify date and event columns in calendar.csv")
                return {}
            
            self.logger.info(f"Using date column: '{date_col}', event column: '{event_col}'")
            
            # Create comprehensive date-to-event mapping
            date_event_mapping = {}
            successful_mappings = 0
            failed_mappings = 0
            
            for idx, row in df_calendar.iterrows():
                date_value = row[date_col]
                event_value = row[event_col]
                
                if pd.notna(date_value) and pd.notna(event_value):
                    date_str = str(date_value).strip()
                    event_str = str(event_value).strip()
                    
                    # Store original format
                    date_event_mapping[date_str] = event_str
                    
                    # Try to parse and normalize the date
                    normalized_date = self.normalize_date_string(date_str)
                    if normalized_date:
                        # Store multiple normalized formats for the same date
                        formats_to_store = [
                            '%Y-%m-%d',     # 2024-01-15
                            '%m/%d/%Y',     # 01/15/2024
                            '%d/%m/%Y',     # 15/01/2024
                            '%Y/%m/%d',     # 2024/01/15
                            '%d-%m-%Y',     # 15-01-2024
                            '%m-%d-%Y',     # 01-15-2024
                            '%Y.%m.%d',     # 2024.01.15
                            '%d.%m.%Y'      # 15.01.2024
                        ]
                        
                        for fmt in formats_to_store:
                            try:
                                formatted_date = normalized_date.strftime(fmt)
                                date_event_mapping[formatted_date] = event_str
                            except:
                                pass
                        
                        successful_mappings += 1
                    else:
                        self.logger.warning(f"Could not parse date format for: {date_str}")
                        failed_mappings += 1
                else:
                    failed_mappings += 1
            
            self.logger.info(f"Calendar mapping summary:")
            self.logger.info(f"  - Successfully processed: {successful_mappings} dates")
            self.logger.info(f"  - Failed to process: {failed_mappings} dates")
            self.logger.info(f"  - Total mappings created: {len(date_event_mapping)}")
            
            # Log some sample mappings for debugging
            if date_event_mapping:
                sample_keys = list(date_event_mapping.keys())[:5]
                self.logger.info(f"Sample date mappings:")
                for key in sample_keys:
                    self.logger.info(f"  - '{key}' -> '{date_event_mapping[key]}'")
            
            return date_event_mapping
            
        except Exception as e:
            self.logger.warning(f"Error reading calendar data: {str(e)}")
            return {}

    def find_event_for_date(self, date_value, date_event_mapping):
        """Enhanced event lookup with multiple date format matching"""
        if not date_event_mapping or pd.isna(date_value):
            return None
        
        date_str = str(date_value).strip()
        
        # Direct lookup first
        if date_str in date_event_mapping:
            self.logger.debug(f"Direct match found for date: {date_str}")
            return date_event_mapping[date_str]
        
        # Try to normalize and find match
        normalized_date = self.normalize_date_string(date_str)
        if normalized_date:
            # Try different formats
            formats_to_try = [
                '%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d',
                '%d-%m-%Y', '%m-%d-%Y', '%Y.%m.%d', '%d.%m.%Y'
            ]
            
            for fmt in formats_to_try:
                try:
                    formatted_date = normalized_date.strftime(fmt)
                    if formatted_date in date_event_mapping:
                        self.logger.debug(f"Format match found: {date_str} -> {formatted_date}")
                        return date_event_mapping[formatted_date]
                except:
                    continue
        
        # Fuzzy matching - check if any key contains or matches parts of the date
        for date_key in date_event_mapping.keys():
            if self._dates_might_match(date_str, str(date_key)):
                self.logger.debug(f"Fuzzy match found: {date_str} -> {date_key}")
                return date_event_mapping[date_key]
        
        return None

    def _dates_might_match(self, date1, date2):
        """Check if two date strings might represent the same date"""
        try:
            norm1 = self.normalize_date_string(date1)
            norm2 = self.normalize_date_string(date2)
            
            if norm1 and norm2:
                return norm1.date() == norm2.date()
        except:
            pass
        
        return False

    def validate_date(self, date_value):
        """Validate if date value is not null, empty, or invalid"""
        if pd.isna(date_value):
            return False
        
        date_str = str(date_value).strip()
        
        # Check if date string is empty or contains only whitespace
        if not date_str or date_str.lower() in ['', 'nan', 'none', 'null']:
            return False
        
        # Try to normalize - if successful, it's a valid date
        return self.normalize_date_string(date_str) is not None

    def check_for_invalid_dates(self, df_input, date_column):
        """Check for invalid dates and return list of invalid rows (excluding NaN dates)"""
        invalid_rows = []
        
        for idx, row in df_input.iterrows():
            date_value = row[date_column]
            
            # Skip NaN dates (don't treat them as invalid)
            if pd.isna(date_value):
                continue
                
            # Only check non-NaN dates for validity
            if not self.validate_date(date_value):
                invalid_rows.append({
                    'row_number': idx + 1,
                    'date_value': date_value
                })
        
        return invalid_rows

    def check_empty_rows(self, df_input, date_column, property_details):
        """Check for empty rows and provide summary"""
        empty_rows_count = 0
        total_rows = len(df_input)
        
        self.logger.info(f"\n=== ROW VALIDATION SUMMARY ===")
        self.logger.info(f"Total rows in data: {total_rows}")
        
        # Check for completely empty rows
        completely_empty = df_input.isnull().all(axis=1).sum()
        self.logger.info(f"Completely empty rows: {completely_empty}")
        
        # Check for rows with missing dates (excluding NaN which are now allowed)
        missing_dates = 0
        nan_dates = 0
        for idx, row in df_input.iterrows():
            date_value = row[date_column]
            if pd.isna(date_value):
                nan_dates += 1
            elif not self.validate_date(date_value):
                missing_dates += 1
        
        self.logger.info(f"Rows with NaN dates (will be ignored): {nan_dates}")
        self.logger.info(f"Rows with invalid dates (non-NaN): {missing_dates}")
        
        # Check for rows with no property data
        rows_with_no_data = 0
        property_columns = [prop_info['name'] for prop_info in property_details.values()]
        
        for idx, row in df_input.iterrows():
            has_data = False
            for col in property_columns:
                if col in row.index and pd.notna(row[col]) and row[col] != 0:
                    has_data = True
                    break
            if not has_data:
                rows_with_no_data += 1
        
        self.logger.info(f"Rows with no property data: {rows_with_no_data}")
        
        valid_rows = total_rows - missing_dates - completely_empty
        self.logger.info(f"Valid rows for processing: {valid_rows}")
        self.logger.info(f"=== END VALIDATION SUMMARY ===\n")
        
        return valid_rows > 0

    def read_beauty_data(self, file_path: str, remove_last_rows: int = 5):
        df_full = pd.read_csv(file_path)

        df_full.drop(df_full.columns[0], axis=1, inplace=True)

        validation_section = df_full.iloc[-remove_last_rows:]

        # Find 'Rate Card' row
        rate_row = validation_section[validation_section.iloc[:, 0].str.lower() == 'rate card']
        if rate_row.empty:
            raise ValueError("No 'Rate Card' row found in validation section.")
        rate_row = rate_row.iloc[0]

        # Find 'Allocation' row
        allocation_row = validation_section[validation_section.iloc[:, 0].str.lower() == 'allocation']
        if allocation_row.empty:
            raise ValueError("No 'Allocation' row found in validation section.")
        allocation_row = allocation_row.iloc[0]

        # Find 'Price Type' row
        price_type_row = validation_section[validation_section.iloc[:, 0].str.lower() == 'price type']
        if price_type_row.empty:
            self.logger.warning("No 'Price Type' row found in validation section. Defaulting to CPM.")
            price_type_row = None
        else:
            price_type_row = price_type_row.iloc[0]

        bp_columns = [col for col in df_full.columns if col not in ['Date', 'Event']]
        property_details = {}

        for col in bp_columns:
            rate_value = pd.to_numeric(rate_row[col], errors='coerce')
            allocation_value = str(allocation_row[col]).strip() if pd.notna(allocation_row[col]) else ''
            
            # Get price type for this column, default to CPM if not found
            if price_type_row is not None:
                price_type_value = str(price_type_row[col]).strip().upper() if pd.notna(price_type_row[col]) else 'CPM'
                # Validate price type
                if price_type_value not in ['CPM', 'CPD']:
                    self.logger.warning(f"Invalid price type '{price_type_value}' for property '{col}'. Defaulting to CPM.")
                    price_type_value = 'CPM'
            else:
                price_type_value = 'CPM'
            
            if pd.notna(rate_value):
                if allocation_value == '':
                    raise ValueError(f"Missing allocation value for property '{col}' in validation section.")
                
                col_idx = df_full.columns.get_loc(col)
                property_details[col_idx] = {
                    'rate': rate_value,
                    'name': col,
                    'allocation': allocation_value,
                    'price_type': price_type_value
                }

        df_input = df_full.iloc[:-remove_last_rows].copy()

        for col in bp_columns:
            df_input.loc[:, col] = pd.to_numeric(df_input[col], errors='coerce')

        column_names = df_input.columns.tolist()
        date_column = 'Date'
        event_column = 'Event'

        return df_input, column_names, property_details, date_column, event_column

    def transform_beauty_data(self, df_input, date_column, event_column, property_details, date_event_mapping):
        transformed_data = []
        skipped_nan_dates = 0
        calendar_matches = 0
        calendar_misses = 0

        if not property_details:
            return pd.DataFrame(), 0

        for idx, row in df_input.iterrows():
            date = row[date_column]
            
            # Skip rows with NaN dates
            if pd.isna(date):
                skipped_nan_dates += 1
                continue
            
            # STRICT CALENDAR MODE: If calendar exists, ALL dates must match or FAIL
            event = None
            
            if date_event_mapping:
                event = self.find_event_for_date(date, date_event_mapping)
                if event:
                    calendar_matches += 1
                    self.logger.debug(f"Calendar event found for {date}: {event}")
                else:
                    # No calendar match found - FAIL THE ENTIRE REPORT
                    calendar_misses += 1
                    self.logger.error(f"❌ CALENDAR MISMATCH ERROR ❌")
                    self.logger.error(f"Date '{date}' from beauty.csv not found in calendar.csv")
                    self.logger.error(f"Report generation stopped due to calendar mismatch")
                    self.logger.error(f"Please ensure all dates in beauty.csv have corresponding entries in calendar.csv")
                    raise ValueError(f"Calendar mismatch: Date '{date}' not found in calendar.csv. Report generation failed.")
            else:
                # No calendar exists, use beauty.csv events as fallback
                beauty_event = row[event_column] if pd.notna(row[event_column]) else None
                if beauty_event and str(beauty_event).strip():
                    event = str(beauty_event).strip()
                    self.logger.debug(f"Using beauty.csv event for {date}: {event}")
                else:
                    event = 'No Event'
                    self.logger.debug(f"No event found for {date}, using 'No Event'")

            # Process all rows (no skipping in this version)
            for col_idx, prop_info in property_details.items():
                prop_name = prop_info['name']
                rate = prop_info['rate']
                allocation_label = prop_info['allocation']
                price_type = prop_info['price_type']

                if prop_name in row.index and pd.notna(row[prop_name]) and row[prop_name] != 0:
                    # Convert numeric values to integers
                    data_value = int(row[prop_name]) if pd.notna(row[prop_name]) else 0
                    rate_value = int(rate) if pd.notna(rate) else 0
                    
                    # Handle different pricing types
                    if price_type == 'CPD':
                        # For CPD: data_value goes to impressions, allocation=1, supply=1
                        # Calculate adjusted rate: impressions * rate / 1000 (rounded)
                        allocation_value = 1
                        supply_value = 1
                        impressions_value = data_value
                        rate_value = round((data_value * rate) / 1000)  # CPD rate calculation
                    else:  # CPM or default
                        # For CPM: allocation=supply=data_value, impressions=0, rate=original
                        allocation_value = data_value
                        supply_value = data_value
                        impressions_value = 0
                        rate_value = int(rate)  # Keep original rate for CPM
                    
                    transformed_row = {
                        'date': date,
                        'event': event,
                        'property': prop_name,
                        'impressions': impressions_value,  # Data value goes here for both CPD and CPM
                        'bu': allocation_label,
                        'allocation': allocation_value,    # Always 1
                        'price_type': price_type,
                        'rate': rate_value,
                        'supply': supply_value,            # Always 1
                        'page': 'BEAUTY'
                    }
                    transformed_data.append(transformed_row)

        # Log event mapping summary
        if date_event_mapping:
            self.logger.info(f"✅ All dates successfully matched with calendar")
            self.logger.info(f"Event mapping summary:")
            self.logger.info(f"  - Calendar events matched: {calendar_matches}")
            self.logger.info(f"  - Skipped NaN dates: {skipped_nan_dates}")
        else:
            self.logger.info(f"Event mapping summary (BEAUTY MODE - fallback to beauty.csv):")
            self.logger.info(f"  - Using beauty.csv events (no calendar found)")
            self.logger.info(f"  - Skipped NaN dates: {skipped_nan_dates}")

        return pd.DataFrame(transformed_data), skipped_nan_dates

    def generate_beauty_report(self):
        try:
            beauty_file_path = self.find_beauty_file()
            os.makedirs(self.output_path, exist_ok=True)

            # Define output file path
            output_csv_path = os.path.join(self.output_path, 'beauty.csv')

            # 🔥 Remove stale output file if exists
            if os.path.exists(output_csv_path):
                os.remove(output_csv_path)
                self.logger.info(f"Removed stale output file: {output_csv_path}")

            # Read calendar data for event mapping
            date_event_mapping = {}
            calendar_mode_active = False
            try:
                calendar_file_path = self.find_calendar_file()
                date_event_mapping = self.read_calendar_data(calendar_file_path)
                if date_event_mapping:
                    self.logger.info(f"✓ Successfully loaded {len(date_event_mapping)} date-event mappings from calendar.csv")
                    self.logger.info("🔒 STRICT CALENDAR MODE: All beauty.csv dates MUST match calendar.csv or report will FAIL")
                else:
                    self.logger.info("! No date-event mappings found in calendar.csv")
                    self.logger.info("📝 BEAUTY MODE: Events will be taken from beauty.csv")
            except FileNotFoundError:
                self.logger.info("! calendar.csv not found in formatted data folder")
                self.logger.info("📝 BEAUTY MODE: Events will be taken from beauty.csv")

            # Load and validate beauty data
            df_input, column_names, property_rates, date_column, event_column = self.read_beauty_data(beauty_file_path)

            if not property_rates:
                self.logger.warning("No property rates found in file — check Rate Card row.")
                return None

            # Log pricing type summary
            cpd_count = sum(1 for prop in property_rates.values() if prop['price_type'] == 'CPD')
            cpm_count = sum(1 for prop in property_rates.values() if prop['price_type'] == 'CPM')
            self.logger.info(f"Pricing type summary: {cpd_count} CPD properties, {cpm_count} CPM properties")

            invalid_rows = self.check_for_invalid_dates(df_input, date_column)
            if invalid_rows:
                self.logger.error(f"\n❌ REPORT GENERATION STOPPED ❌")
                self.logger.error(f"Found {len(invalid_rows)} row(s) with invalid dates (non-NaN):")
                for invalid_row in invalid_rows:
                    self.logger.error(f"  • Row {invalid_row['row_number']}: Invalid date - '{invalid_row['date_value']}'")
                self.logger.error(f"\nPlease fix the invalid dates in the beauty.csv file before generating the report.")
                self.logger.error(f"Note: NaN dates will be ignored and are not considered invalid.")
                self.logger.error(f"Report will not be generated until all non-NaN dates are valid.")
                return None

            if not self.check_empty_rows(df_input, date_column, property_rates):
                self.logger.warning("No valid rows found for processing.")
                return None

            df_output, skipped_rows = self.transform_beauty_data(
                df_input, date_column, event_column, property_rates, date_event_mapping
            )

            if df_output.empty:
                self.logger.warning("No data generated for beauty report after validation.")
                return None

            # Convert numeric columns
            for col in ['allocation', 'supply', 'rate', 'impressions']:
                if col in df_output.columns:
                    df_output[col] = pd.to_numeric(df_output[col], errors='coerce').fillna(0).astype(int)

            # Save output
            df_output.to_csv(output_csv_path, index=False)

            # Validate output creation
            if not os.path.exists(output_csv_path):
                self.logger.error("Expected output file was not created.")
                return None

            # Calculate revenue based on pricing type
            cpd_revenue = 0
            cpm_revenue = 0
            
            for _, row in df_output.iterrows():
                if row['price_type'] == 'CPD':
                    # For CPD: revenue = rate * allocation
                    cpd_revenue += row['rate'] * row['allocation']
                else:  # CPM
                    # For CPM: revenue = (rate/1000) * allocation
                    cpm_revenue += (row['rate'] / 1000) * row['allocation']
            
            total_revenue = int(cpd_revenue + cpm_revenue)
            
            self.logger.info(f"\n✅ REPORT GENERATED SUCCESSFULLY ✅")
            self.logger.info(f"=== REPORT SUMMARY ===")
            if date_event_mapping:
                self.logger.info(f"Mode: STRICT CALENDAR MODE (all dates matched)")
            else:
                self.logger.info(f"Mode: BEAUTY MODE (fallback events)")
            self.logger.info(f"CPD Revenue: {int(cpd_revenue):,}")
            self.logger.info(f"CPM Revenue: {int(cpm_revenue):,}")
            self.logger.info(f"Total Revenue Beauty Page: {total_revenue:,}")
            self.logger.info(f"Report saved to: {output_csv_path}")
            self.logger.info(f"=== END REPORT SUMMARY ===")

            return df_output

        except Exception as e:
            self.logger.error(f"❌ Error generating beauty report: {str(e)}")
            return None

def main():
    """Main function to run beauty report generation"""
    generator = BeautyReportGenerator()
    generator.generate_beauty_report()

if __name__ == "__main__":
    main()
