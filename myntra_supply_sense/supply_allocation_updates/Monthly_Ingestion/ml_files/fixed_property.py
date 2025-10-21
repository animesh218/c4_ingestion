import pandas as pd
import calendar
from datetime import datetime
import os
import logging
import sys

# Configure logging
logging.basicConfig(
    level=logging.WARNING,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

class InputToCSVTransformer:
    """Class that transforms input data format to CSV format."""

    def __init__(self, input_file=None, calendar_file=None, logger=None):
        """Initialize the transformer with a logger, input file, and calendar file."""
        self.logger = logger or logging.getLogger(self.__class__.__name__)
        self.input_file = input_file
        self.calendar_file = calendar_file
        self.calendar_df = None

    def load_calendar(self):
        """Load the calendar CSV file."""
        try:
            self.calendar_df = pd.read_csv(self.calendar_file)
            self.calendar_df.columns = self.calendar_df.columns.str.strip()
            
            self.logger.info(f"Calendar columns loaded: {list(self.calendar_df.columns)}")
            self.logger.info(f"Sample date values: {self.calendar_df['date'].head().tolist()}")

            # Check for 'date' column (lowercase)
            if 'date' not in self.calendar_df.columns:
                self.logger.error(f"'date' column not found in calendar.csv. Available columns: {list(self.calendar_df.columns)}")
                raise ValueError("date column not found in calendar.csv")
            
            # Convert date column to datetime with flexible parsing
            self.calendar_df['date'] = pd.to_datetime(self.calendar_df['date'], 
                                                     format='mixed', 
                                                     dayfirst=True)

            # Check for 'event' column (lowercase)
            if 'event' not in self.calendar_df.columns:
                self.logger.error("event column not found in calendar.csv")
                raise ValueError("event column not found in calendar.csv")

            self.calendar_df['event'] = self.calendar_df['event'].fillna('ALL')

            self.logger.info(f"Loaded calendar with {len(self.calendar_df)} dates")
            self.logger.info(f"Date range: {self.calendar_df['date'].min()} to {self.calendar_df['date'].max()}")

        except Exception as e:
            self.logger.error(f"Error loading calendar file: {str(e)}")
            raise

    def get_event_for_date(self, date_str):
        """Get event for a specific date from calendar."""
        try:
            date_obj = pd.to_datetime(date_str)
            matching_row = self.calendar_df[self.calendar_df['date'] == date_obj]
            
            if not matching_row.empty:
                return matching_row.iloc[0]['event']
            else:
                return 'ALL'  # Default event if date not found
                
        except Exception as e:
            self.logger.warning(f"Error getting event for date {date_str}: {str(e)}")
            return 'ALL'

    def clean_rate_value(self, rate_str):
        """Clean rate value by removing commas and converting to integer."""
        if isinstance(rate_str, str):
            # Remove commas and convert to integer
            return int(rate_str.replace(',', ''))
        return int(rate_str)

    def map_to_page_type(self, name, page_mapping):
        """Map property name and page mapping to page type (SOCIAL/CRM)."""
        name = str(name).upper()
        page_mapping = str(page_mapping).upper()
        
        # Check if it's a social media property
        if any(social_term in name for social_term in ['INSTAGRAM', 'FACEBOOK']):
            return 'SOCIAL'
        # Check if it's a notification/CRM property
        elif any(crm_term in name for crm_term in ['PUSH', 'NOTIFICATION', 'IN APP']):
            return 'CRM'
        else:
            return 'SOCIAL'  # Default

    def map_bu_allocation(self, bu_allocation):
        """Map BU allocation, using actual values or fallback for missing/invalid data."""
        # Handle missing or NaN values
        if pd.isna(bu_allocation) or bu_allocation == '' or str(bu_allocation).strip() == '':
            self.logger.warning("Empty or missing BU Allocation value, using fallback: 'OPEN ALLOCATION'")
            return 'OPEN ALLOCATION'
        
        # Use the actual value from the column, cleaned up
        bu_str = str(bu_allocation).strip()
        
        # Only apply minimal cleaning - preserve the original value structure
        return bu_str

    def map_supply_value(self, supply_str):
        """Map supply value, handling special cases like '20 notif a month'."""
        supply_str = str(supply_str).lower().strip()
        
        if 'notif' in supply_str and 'month' in supply_str:
            return 1  # Convert monthly to daily
        else:
            try:
                return int(supply_str)
            except:
                return 1  # Default

    def map_allocation_value(self, allocation_str):
        """Map allocation value using the same logic as supply value."""
        # Use the same logic as supply value mapping
        return self.map_supply_value(allocation_str)

    def transform_input_to_csv_format(self):
        """Transform input data format to CSV format based on calendar mapping."""
        self.logger.info(f"Transforming input data to CSV format using calendar mapping")

        try:
            # Load calendar first
            self.load_calendar()

            # Read the input CSV
            df = pd.read_csv(self.input_file)

            # Clean column names
            df.columns = df.columns.str.strip()

            self.logger.info(f"Available columns: {list(df.columns)}")
            self.logger.info(f"Processing {len(df)} rows of input data")

            # Column validation - updated to include allocation column
            expected_cols = ['Name', 'Rate', 'No of slots per day', 'BU Allocation', 'Page Mapping']
            missing_cols = [col for col in expected_cols if col not in df.columns]
            if missing_cols:
                raise ValueError(f"Missing columns in input file: {missing_cols}")

            # Create list to store all transformed data
            transformed_data = []

            # Get unique dates from calendar
            unique_dates = self.calendar_df['date'].unique()

            # Process each row in input data for each date in calendar
            for _, row in df.iterrows():
                try:
                    # Clean and transform the data
                    property_name = str(row['Name']).upper()
                    rate = self.clean_rate_value(row['Rate'])
                    page_type = self.map_to_page_type(row['Name'], row.get('Page Mapping', ''))
                    supply = self.map_supply_value(row.get('No of slots per day', 1))
                    
                    # Use allocation value with same logic as supply
                    # If there's a specific allocation column, use it; otherwise use supply value
                    if 'Allocation' in row and pd.notna(row['Allocation']):
                        allocation = self.map_allocation_value(row['Allocation'])
                    else:
                        # Use the same value as supply if no specific allocation is provided
                        allocation = supply
                    
                    bu_allocation = self.map_bu_allocation(row.get('BU Allocation', 'Open Allocation'))

                    # Create entry for each date in calendar
                    for date_obj in unique_dates:
                        date_str = date_obj.strftime('%Y-%m-%d')
                        event = self.get_event_for_date(date_str)

                        transformed_row = {
                            'date': date_str,
                            'property': property_name,
                            'price_type': 'CPD',
                            'rate': rate,
                            'page': page_type,
                            'supply': supply,
                            'allocation': allocation,  # Now uses dynamic allocation instead of hardcoded 1
                            'bu': bu_allocation,
                            'event': event,
                            'impressions': 1
                        }

                        transformed_data.append(transformed_row)

                except Exception as e:
                    self.logger.error(f"Error processing row {row.name}: {str(e)}")
                    continue

            # Create DataFrame from transformed data
            result_df = pd.DataFrame(transformed_data)

            if len(result_df) == 0:
                raise ValueError("No data was successfully transformed")

            # Output sanity checks
            if (result_df['rate'] <= 0).any():
                self.logger.warning("Some rates in the output are zero or negative.")
            if (result_df['supply'] <= 0).any():
                self.logger.warning("Some supply values in the output are zero or negative.")
            if (result_df['allocation'] <= 0).any():  # Added allocation check
                self.logger.warning("Some allocation values in the output are zero or negative.")

            # Duplicate row detection
            duplicate_rows = result_df.duplicated(subset=['date', 'property', 'event'])
            if duplicate_rows.any():
                self.logger.warning(f"{duplicate_rows.sum()} duplicate rows found in the output.")

            self.logger.info(f"Successfully transformed to {len(result_df)} rows")
            return result_df

        except Exception as e:
            self.logger.error(f"Error transforming data: {str(e)}")
            raise

    def generate_verification_info(self, result_df):
        """Generate verification information."""
        self.logger.info("Generating verification information")
        try:
            # Get unique months in the dataset
            result_df['month_year'] = pd.to_datetime(result_df['date']).dt.strftime('%B %Y')
            unique_months = result_df['month_year'].unique()
            unique_events = result_df['event'].unique()
            
            verification_lines = [
                "Verification Report",
                "====================",
                f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                f"Total rows in output: {len(result_df):,}",
                f"Unique properties: {result_df['property'].nunique()}",
                f"Months covered: {', '.join(sorted(unique_months))}",
                f"Events covered: {', '.join(sorted(unique_events))}",
                ""
            ]
            
            # Add details for each month
            for month_year in sorted(unique_months):
                month_data = result_df[result_df['month_year'] == month_year]
                first_date = month_data['date'].min()
                first_day_data = month_data[month_data['date'] == first_date]
                
                verification_lines.extend([
                    f"Month: {month_year}",
                    f"  - Total rows: {len(month_data):,}",
                    f"  - Unique properties: {month_data['property'].nunique()}",
                    f"  - Days covered: {month_data['date'].nunique()}",
                    f"  - Sum of rates for first day ({first_date}): {first_day_data['rate'].sum():,}",
                    ""
                ])
            
            # Add event distribution
            verification_lines.append("Event Distribution:")
            for event in sorted(unique_events):
                event_count = len(result_df[result_df['event'] == event])
                verification_lines.append(f"  - {event}: {event_count:,} rows")
            
            return "\n".join(verification_lines)
            
        except Exception as e:
            self.logger.error(f"Error generating verification info: {str(e)}")
            return "Error generating verification information."

def transform_input_data_to_csv(input_file, calendar_file):
    """
    Transform input data format to CSV format based on calendar mapping.

    Args:
        input_file (str): Path to the input CSV file
        calendar_file (str): Path to the calendar CSV file with date and event columns

    Returns:
        tuple: A tuple containing the generated DataFrame and CSV filename
    """
    # Create logger
    logger = logging.getLogger("InputToCSVTransformer")

    # Initialize transformer
    transformer = InputToCSVTransformer(input_file=input_file, calendar_file=calendar_file, logger=logger)

    # Get output directory relative to script location
    output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "output")

    # Transform the data
    result_df = transformer.transform_input_to_csv_format()

    if result_df is None or len(result_df) == 0:
        raise ValueError("Failed to transform data")

    # Generate filename based on date range
    min_date = pd.to_datetime(result_df['date']).min()
    max_date = pd.to_datetime(result_df['date']).max()
    
    # Always use the same filename for consistency
    csv_filename = os.path.join(output_dir, "fixed_property.csv")

    # Save CSV
    result_df.to_csv(csv_filename, index=False)

    return result_df, csv_filename

def main():
    try:
        # Setup directories
        input_dir = 'input'
        output_dir = 'output'
        
        # Get paths relative to script location
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        input_filename = os.path.join(base_dir, "data", "extract_data", "formatted", "fixed_property.csv")
        
        # Calendar file name
        calendar_filename = os.path.join(base_dir, "data", "extract_data", "formatted", "calendar.csv")
        
        # Check if files exist
        if not os.path.exists(input_filename):
            print(f"Error: Input file '{input_filename}' not found.")
            return
            
        if not os.path.exists(calendar_filename):
            print(f"Error: Calendar file '{calendar_filename}' not found.")
            print("Please create calendar.csv with columns: date, event")
            return

        # Transform data
        df, csv_file = transform_input_data_to_csv(input_filename, calendar_filename)

        # Print summary
        print(f"Successfully transformed data using calendar mapping!")
        print(f"Output file: {csv_file}")
        print(f"Date range: {df['date'].min()} to {df['date'].max()}")
        print(f"Properties included: {', '.join(sorted(df['property'].unique()))}")
        print(f"Events included: {', '.join(sorted(df['event'].unique()))}")

    except Exception as e:
        print(f"An error occurred: {e}")

# Run the main function
if __name__ == "__main__":
    main()