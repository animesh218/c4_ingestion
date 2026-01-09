import pandas as pd
from datetime import datetime, timedelta
import re
import os
import json
import sys
import logging
from pathlib import Path

class DataProcessor:
    """Base class for all data processors with common methods."""
    
    def __init__(self, output_dir=None):
        """Initialize the processor."""
        if output_dir is None:
            # Default to 'output' directory in current working directory
            self.output_dir = Path.cwd() / "output"
        else:
            self.output_dir = Path(output_dir)
        
        # Initialize verification data
        self.verification_data = {}
        
        # Ensure output directory exists
        self.ensure_directory_exists(self.output_dir)

    def ensure_directory_exists(self, directory):
        """Ensure the output directory exists."""
        directory = Path(directory)
        if not directory.exists():
            try:
                directory.mkdir(parents=True, exist_ok=True)
                print(f"Created directory: {directory}")
            except Exception as e:
                print(f"Error creating directory: {str(e)}")
                raise

    @staticmethod
    def clean_currency(value):
        """Clean currency values by removing symbols and formatting."""
        if isinstance(value, str):
            # Remove currency symbols, spaces, and convert to float
            return float(re.sub(r'[₹\s,]', '', value))
        return float(value)

    @staticmethod
    def filter_total_rows(df, column_name):
        """Filter out rows where the specified column contains 'Total' (case-insensitive)."""
        if column_name in df.columns:
            # Create a mask to exclude rows with 'Total' (case-insensitive)
            mask = ~df[column_name].astype(str).str.lower().str.contains('total', na=False)
            filtered_df = df[mask].copy()
            
            # Count filtered rows for logging
            original_count = len(df)
            filtered_count = len(filtered_df)
            if original_count != filtered_count:
                print(f"Filtered out {original_count - filtered_count} 'Total' rows from {column_name}")
            
            return filtered_df
        else:
            print(f"Warning: Column '{column_name}' not found in dataframe")
            return df

class PLAProcessor(DataProcessor):
    """Class that processes PLA data."""

    def __init__(self, output_dir=None):
        """Initialize the PLA processor."""
        super().__init__(output_dir)
        self.property_map = self._load_property_map()

    def _load_property_map(self):
        """Load property_map from JSON file or environment override.

        Loading order:
        - Path from `PROPERTY_MAP_PATH` environment variable (if set)
        - `Monthly_Ingestion/config/property_map.json` next to this module
        - Fallback to built-in default mapping
        """
        # Default hardcoded mapping (fallback)
        # default_map = {
        #     "Men's Casual Wear": "PLA - MCW",
        #     "Men's Work Wear": "PLA - MWW",
        #     "Men's Essentials": "PLA - MEN ESSENTIALS",
        #     "International Brands": "PLA - IB",
        #     "Jewellery": "PLA - JEWELLERY",
        #     "Watches and Wearables": "PLA - WATCHES AND WEARABLES",
        #     "Women's LTA": "PLA - WOMEN LTA",
        #     "Men's LTA & Eyewear": "PLA - MEN LTA",
        #     "Lingerie and Loungewear": "PLA - LINGERIE AND LOUNGEWEAR",
        #     "Personal Care": "PLA - PC",
        #     "Home Furnishing": "PLA - HOME FURNISHING",
        #     "MEL": "PLA - MEL"
        # }

        # Check environment override
        env_path = os.environ.get('PROPERTY_MAP_PATH')
        candidates = []
        if env_path:
            candidates.append(Path(env_path))

        # Default config location: ../config/property_map.json (two levels up from ml_files)
        try:
            module_dir = Path(__file__).resolve().parent
            default_config = module_dir.parent / 'config' / 'property_map.json'
            candidates.append(default_config)
        except Exception:
            # If any path resolution fails, just rely on env or default_map
            pass

        for candidate in candidates:
            try:
                if candidate and Path(candidate).exists():
                    with open(candidate, 'r', encoding='utf-8') as fh:
                        data = json.load(fh)
                        if isinstance(data, dict):
                            # Ensure keys/values are strings
                            cleaned = {str(k): str(v) for k, v in data.items()}
                            print(f"Loaded property_map from {candidate}")
                            return cleaned
                        else:
                            print(f"Warning: property_map JSON at {candidate} is not an object/dict. Using fallback.")
            except Exception as e:
                print(f"Warning: Failed to load property_map from {candidate}: {e}")

        # print("Using built-in default property_map mapping (no valid JSON found)")
        # return default_map

    def translate_property_for_global(self, property_name):
        """
        Translate property name for global preferences (replace ' with *).
        
        Args:
            property_name (str): Property name with apostrophes
            
        Returns:
            str: Property name with apostrophes replaced by asterisks for global preferences
        """
        if property_name:
            return property_name.replace("'", "*")
        return property_name

    def translate_property_for_api(self, property_name):
        """
        Translate property name for API (keep apostrophes as-is).
        
        Args:
            property_name (str): Property name
            
        Returns:
            str: Property name with apostrophes (API format)
        """
        return property_name

    def get_property_for_target_system(self, property_name, target_system="api"):
        """
        Get property name formatted for the target system.
        
        Args:
            property_name (str): Base property name (stored with apostrophes in JSON)
            target_system (str): "api" (keeps apostrophes) or "global" (replaces with asterisks)
            
        Returns:
            str: Translated property name
        """
        if target_system.lower() == "global":
            return self.translate_property_for_global(property_name)
        elif target_system.lower() == "api":
            return self.translate_property_for_api(property_name)
        else:
            # Default to API format
            return self.translate_property_for_api(property_name)
    
    def process_data(self, input_df, dates_list, event_map):
        """Process PLA data from input dataframe using specific dates."""
        print("Processing PLA data")

        try:
            # Get first column name
            first_col = input_df.columns[0]
            
            # Filter out 'Total' rows before processing
            filtered_df = self.filter_total_rows(input_df, first_col)

            # Clean the price values
            filtered_df['Floor Price PLA'] = filtered_df['Floor Price PLA'].apply(self.clean_currency)

            # Create mappings (excluding Total rows)
            bu_to_target = dict(zip(filtered_df[first_col], filtered_df['PLA TARGET']))
            bu_to_rate = dict(zip(filtered_df[first_col], filtered_df['Floor Price PLA']))

            # Group BUs by rate to determine property assignment
            rate_groups = {}
            for bu, rate in bu_to_rate.items():
                if pd.notna(bu) and pd.notna(rate):
                    if str(bu).lower().strip() == 'total':
                        continue
                    rate_float = float(rate)
                    if rate_float not in rate_groups:
                        rate_groups[rate_float] = []
                    rate_groups[rate_float].append(bu)

            # Determine property assignment based on rate grouping logic
            bu_to_property = {}
            
            # Find the rate group with maximum BUs
            max_group_size = 0
            max_group_rate = None
            
            for rate, bus_with_rate in rate_groups.items():
                if len(bus_with_rate) > max_group_size:
                    max_group_size = len(bus_with_rate)
                    max_group_rate = rate
            
            # Assign properties based on maximum group logic
            for rate, bus_with_rate in rate_groups.items():
                if rate == max_group_rate:
                    # This is the largest group -> assign all to "PLA"
                    for bu in bus_with_rate:
                        bu_to_property[bu] = "PLA"
                else:
                    # All other groups -> use individual property mapping
                    for bu in bus_with_rate:
                        if bu in self.property_map:
                            bu_to_property[bu] = self.property_map[bu]
                        else:
                            # Error: unmapped property in non-maximum group
                            raise ValueError(f"BU '{bu}' with rate ₹{rate} is not present in property mapping. "
                                             f"Only the largest rate group (₹{max_group_rate} with {max_group_size} BUs) "
                                             f"is assigned to 'PLA'. All other BUs must be mapped in property_map.")

            # Prepare data
            rows = []
            total_days = len(dates_list)
            total_monthly_target = 0

            for bu, rev in bu_to_target.items():
                if pd.notna(bu) and pd.notna(rev):  # Skip rows with NaN values
                    # Additional check to ensure we're not processing any 'Total' entries
                    if str(bu).lower().strip() == 'total':
                        continue
                        
                    revenue_inr = float(rev) * 1e7  # Convert crores to INR
                    total_monthly_target += revenue_inr
                    daily_rev = revenue_inr / total_days
                    rate = float(bu_to_rate.get(bu, 0))

                    if rate > 0:
                        daily_inventory = round(daily_rev / rate)
                        property_name = bu_to_property.get(bu, "PLA")  # Use our determined property

                        for date in dates_list:
                            # Get event name for this date from event_map
                            event_name = event_map.get(date, "ALL")

                            rows.append({
                                "date": date,
                                "event": event_name,
                                "property": property_name,
                                "bu": bu,
                                "allocation": daily_inventory,
                                "supply": None,
                                "page": "SEARCH",
                                "rate": rate,
                                "price_type": "CPC",
                                "impressions": 0
                            })

            # Create DataFrame
            df = pd.DataFrame(rows)

            # Convert 'rate' column to float for PLA
            if not df.empty and 'rate' in df.columns:
                df['rate'] = df['rate'].astype(float)

            if not df.empty:
                # Set SUPPLY = ALLOCATION for mapped properties (those not grouped as "PLA")
                mapped_properties = [prop for prop in bu_to_property.values() if prop != "PLA"]
                df.loc[df["property"].isin(mapped_properties), "supply"] = df["allocation"]

                # Compute daily total ALLOCATION for PLA grouped properties
                for date in dates_list:
                    # Sum ALLOCATION for PLA properties on this date
                    total_supply = df.loc[
                        (df["date"] == date) & (df["property"] == "PLA"),
                        "allocation"
                    ].sum()

                    # Assign total_supply to SUPPLY for PLA properties
                    df.loc[
                        (df["date"] == date) & (df["property"] == "PLA"),
                        "supply"
                    ] = total_supply

                # Verification calculations
                first_date = df["date"].iloc[0]
                first_date_df = df[df["date"] == first_date]
                total_daily_revenue = (first_date_df["allocation"] * first_date_df["rate"]).sum()
                monthly_revenue = total_daily_revenue * total_days

                # Validation
                expected_total = sum(rev for bu, rev in bu_to_target.items() if pd.notna(bu) and pd.notna(rev) and str(bu).lower().strip() != 'total')
                calculated_total = monthly_revenue/1e7

                print("\n=== PLA VALIDATION ===")
                print(f"Expected Monthly Revenue (Sum of PLA TARGET): ₹{expected_total:.2f} Cr")
                print(f"Calculated Monthly Revenue: ₹{calculated_total:.2f} Cr")

                # Print rate grouping information
                print("\n=== RATE GROUPING SUMMARY ===")
                print(f"Maximum group size: {max_group_size} BUs with rate ₹{max_group_rate}")
                print(f"Only the largest rate group is assigned to 'PLA'\n")

                if abs(expected_total - calculated_total) < 0.01:  # Allow small rounding differences
                    print("✓ VALIDATION PASSED: Monthly revenue matches PLA TARGET column in input")
                else:
                    print(f"❌ VALIDATION FAILED: Monthly revenue {calculated_total:.2f} Cr does not match PLA TARGET {expected_total:.2f} Cr")
                    print(f"   Difference: {abs(expected_total - calculated_total):.2f} Cr")

                # Save to CSV
                output_filename = self.output_dir / "PLA.csv"
                df.to_csv(output_filename, index=False)
                print(f"PLA data saved to {output_filename}")

                return df
            else:
                print("No data to process for PLA")
                return None

        except Exception as e:
            print(f"Error processing PLA data: {str(e)}")
            return None

class MonetisedProcessor(DataProcessor):
    """Class that processes Monetised data."""

    def __init__(self, output_dir=None, property_name="MONETISED"):
        """Initialize the Monetised processor."""
        super().__init__(output_dir)
        self.property_name = property_name
        self.monthly_revenue_base = 1e7  # 1 Cr = 10^7

    def find_floor_price_column(self, input_df, column_name):
        """Find the Floor Price column adjacent to the given column."""
        columns = input_df.columns.tolist()
        
        # Find the index of the target column
        try:
            col_index = columns.index(column_name)
        except ValueError:
            print(f"Warning: Column '{column_name}' not found in dataframe")
            return None
        
        # Look for Floor Price column near the target column
        # Check columns around the target column
        for offset in [1, -1, 2, -2]:  # Check adjacent columns first, then wider range
            check_index = col_index + offset
            if 0 <= check_index < len(columns):
                check_col = columns[check_index]
                if isinstance(check_col, str) and 'floor price' in check_col.lower():
                    print(f"Found Floor Price column '{check_col}' for {column_name}")
                    return check_col
        
        # If not found near the target column, search all columns
        for col in columns:
            if isinstance(col, str) and 'floor price' in col.lower() and col != 'Floor Price PLA':
                print(f"Found Floor Price column '{col}' for {column_name}")
                return col
        
        print(f"Warning: Could not find Floor Price column for {column_name}")
        return None

    def validate_uniform_rates(self, floor_prices, property_name):
        """Validate that all floor prices are the same."""
        if len(floor_prices) == 0:
            return True, None
        
        # Convert to list and remove any NaN values
        valid_rates = [rate for rate in floor_prices if pd.notna(rate)]
        
        if len(valid_rates) == 0:
            return True, None
        
        # Check if all rates are the same
        unique_rates = list(set(valid_rates))
        
        if len(unique_rates) > 1:
            return False, unique_rates
        
        return True, unique_rates[0]

    def process_data(self, input_df, dates_list, event_map, column_name='SDA'):
        """Process Monetised data from input dataframe using specific dates."""
        print(f"Processing {self.property_name} data using column {column_name}")

        try:
            # Get first column name
            first_col = input_df.columns[0]
            
            # Filter out 'Total' rows before processing
            filtered_df = self.filter_total_rows(input_df, first_col)

            # Find the Floor Price column for this data type
            floor_price_col = self.find_floor_price_column(input_df, column_name)
            
            if floor_price_col is None:
                print(f"❌ VALIDATION FAILED: Could not find Floor Price column for {column_name}")
                print(f"SKIPPING {self.property_name} sheet generation - Floor Price column not found.")
                print(f"No {self.property_name.lower()}.csv file will be created.")
                return None

            # Extract required data including floor price
            required_cols = [first_col, column_name, floor_price_col]
            valid_data = filtered_df[required_cols].dropna()
            
            # Additional filtering to ensure no 'Total' entries slip through
            valid_data = valid_data[~valid_data[first_col].astype(str).str.lower().str.contains('total', na=False)]

            # Extract floor prices for validation
            floor_prices = valid_data[floor_price_col].astype(float).tolist()
            
            # Validate uniform rates
            is_uniform, rate_info = self.validate_uniform_rates(floor_prices, self.property_name)
            
            if not is_uniform:
                print(f"\n❌ RATE VALIDATION FAILED for {self.property_name}")
                print(f"Found multiple different rates in {floor_price_col}: {sorted(rate_info)}")
                print(f"All rates must be the same for {self.property_name} processing.")
                print(f"SKIPPING {self.property_name} sheet generation due to rate inconsistency.")
                print(f"Please ensure all rows have the same floor price value.")
                print(f"No {self.property_name.lower()}.csv file will be created.")
                return None
            
            # If we reach here, rates are uniform
            uniform_rate = rate_info
            print(f"✓ RATE VALIDATION PASSED: All {self.property_name} rates are uniform at ₹{uniform_rate}")

            data = {
                "bu": valid_data[first_col].tolist(),
                "sda": valid_data[column_name].astype(float).tolist(),
                "floor_price": floor_prices
            }

            # Create DataFrame
            df = pd.DataFrame(data)
            total_days = len(dates_list)

            # Calculate Revenue & Inventory using the uniform floor price
            df["monthly_revenue"] = df["sda"].astype(float) * self.monthly_revenue_base
            df["revenue_per_day"] = df["monthly_revenue"] / total_days
            df["allocation"] = (df["revenue_per_day"] * 1000) / uniform_rate  # Using uniform rate
            df["allocation"] = df["allocation"].round().astype(int)

            # Add static fields
            df["supply"] = 0  # Will be calculated next
            df["page"] = "SEARCH"
            df["price_type"] = "CPM"
            df["impressions"] = 0

            # Calculate total supply
            daily_supply = df["allocation"].sum()
            df["supply"] = daily_supply

            # Calculate total revenue using uniform rate
            total_daily_revenue = (df["allocation"] * uniform_rate).sum() / 1000  # Divide by 1000 for CPM rate
            monthly_revenue_calc = total_daily_revenue * total_days

            # Validation
            expected_total = df["sda"].sum()
            calculated_total = monthly_revenue_calc/1e7

            print(f"\n=== {self.property_name} VALIDATION ===")
            print(f"Expected Monthly Revenue (Sum of {column_name}): ₹{expected_total:.2f} Cr")
            print(f"Calculated Monthly Revenue: ₹{calculated_total:.2f} Cr")

            if abs(expected_total - calculated_total) < 0.01:  # Allow small rounding differences
                print(f"✓ VALIDATION PASSED: Monthly revenue matches {column_name} column in input")
            else:
                print(f"❌ VALIDATION FAILED: Monthly revenue {calculated_total:.2f} Cr does not match {column_name} {expected_total:.2f} Cr")
                print(f"   Difference: {abs(expected_total - calculated_total):.2f} Cr")

            # Expand for all dates with proper event names
            final_rows = []
            for date in dates_list:
                event_name = event_map.get(date, "ALL")

                for _, row in df.iterrows():
                    # Final safety check to avoid 'Total' entries
                    if str(row["bu"]).lower().strip() == 'total':
                        continue
                        
                    final_rows.append({
                        "date": date,
                        "event": event_name,
                        "property": self.property_name,
                        "bu": row["bu"],
                        "rate": uniform_rate,  # Using uniform rate for all rows
                        "allocation": row["allocation"],
                        "supply": row["supply"],
                        "page": row["page"],
                        "price_type": row["price_type"],
                        "impressions": row["impressions"]
                    })

            final_df = pd.DataFrame(final_rows)

            # Convert 'rate' column to integer
            if not final_df.empty and 'rate' in final_df.columns:
                final_df['rate'] = final_df['rate'].astype(int)

            # Save as CSV
            output_filename = self.output_dir / f"{self.property_name.lower()}.csv"
            final_df.to_csv(output_filename, index=False)
            print(f"{self.property_name} data saved to {output_filename}")

            return final_df

        except Exception as e:
            print(f"Error processing {self.property_name} data: {str(e)}")
            return None

class WorkflowManager:
    """Class that manages the workflow of the data processing."""

    def __init__(self, output_dir=None):
        """Initialize the workflow manager with processors."""
        if output_dir is None:
            # Default to 'output' directory in current working directory
            self.output_dir = Path.cwd() / "output"
        else:
            self.output_dir = Path(output_dir)

        # Ensure output directory exists
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Initialize processors
        self.pla_processor = PLAProcessor(self.output_dir)
        self.monetised_processor = MonetisedProcessor(self.output_dir)
        self.zeroslot_processor = MonetisedProcessor(self.output_dir, "MONETISED_ZEROSLOT")
        self.pca_processor = MonetisedProcessor(self.output_dir, "PCA")

    def find_zeroslot_column(self, df):
        """Find the zero slot column in the dataframe."""
        zeroslot_col = None
        for col in df.columns:
            if isinstance(col, str) and ('0th' in col or 'zeroslot' in col.lower() or 'zero slot' in col.lower()):
                zeroslot_col = col
                break

        if not zeroslot_col:
            print("Warning: Could not find SDA(0th slot) column. Using 'SDA(0th slot)' as default name.")
            zeroslot_col = 'SDA(0th slot)'

        return zeroslot_col

    def find_pca_column(self, df):
        """Find the PCA column in the dataframe."""
        pca_col = None
        for col in df.columns:
            if isinstance(col, str) and 'pca' in col.lower():
                pca_col = col
                break

        if not pca_col:
            print("Warning: Could not find PCA column. Using 'PCA' as default name.")
            pca_col = 'PCA'

        return pca_col

    def resolve_input_path(self, file_path, default_filename=None):
        """
        Resolve input file path to handle various formats.
        
        Args:
            file_path: Path provided by user (can be absolute, relative, or filename)
            default_filename: Default filename if only directory is provided
            
        Returns:
            Path object pointing to the file
        """
        path = Path(file_path)
        
        # If it's an absolute path and exists, use it
        if path.is_absolute() and path.exists():
            return path
        
        # If it's a relative path from current directory
        cwd_path = Path.cwd() / path
        if cwd_path.exists():
            return cwd_path
        
        # Check in 'input' directory in current working directory
        input_dir = Path.cwd() / "input"
        input_path = input_dir / path.name
        if input_path.exists():
            return input_path
        
        # Check if it's just a filename in current directory
        if path.name == str(path) and (Path.cwd() / path.name).exists():
            return Path.cwd() / path.name
        
        # If path doesn't exist anywhere, return the original path
        # (this will allow appropriate error handling later)
        return path

    def load_data_and_events_from_csv(self, main_data_csv, events_csv):
        """Load data from main CSV and event mapping from events CSV."""
        event_map = {}
        dates_list = []
        input_df = None
        
        try:
            # Resolve main data CSV path
            main_data_path = self.resolve_input_path(main_data_csv)
            
            # Load the main data CSV
            if not main_data_path.exists():
                print(f"Error: Main data CSV file not found: {main_data_path}")
                print(f"Searched locations:")
                print(f"  - Absolute path: {main_data_csv}")
                print(f"  - Relative to current directory: {Path.cwd() / main_data_csv}")
                print(f"  - In 'input' directory: {Path.cwd() / 'input' / Path(main_data_csv).name}")
                return None, {}, []
            
            print(f"Loading main data from {main_data_path}")
            try:
                input_df = pd.read_csv(main_data_path)
                print(f"Main data loaded with shape: {input_df.shape}")
                print(f"Main data columns: {input_df.columns.tolist()}")
                
            except Exception as e:
                print(f"Error loading main data CSV: {str(e)}")
                return None, {}, []
            
            # Resolve events CSV path
            events_path = self.resolve_input_path(events_csv)
            
            # Load the events CSV
            if not events_path.exists():
                print(f"Error: Events CSV file not found: {events_path}")
                print(f"Searched locations:")
                print(f"  - Absolute path: {events_csv}")
                print(f"  - Relative to current directory: {Path.cwd() / events_csv}")
                print(f"  - In 'input' directory: {Path.cwd() / 'input' / Path(events_csv).name}")
                return None, {}, []
            
            print(f"Loading events data from {events_path}")
            try:
                event_df = pd.read_csv(events_path)
                print(f"Events data loaded with columns: {event_df.columns.tolist()}")
                
                # Handle different column name variations
                date_col = None
                event_col = None
                
                for col in event_df.columns:
                    col_lower = str(col).lower().strip()
                    if 'date' in col_lower:
                        date_col = col
                    elif 'event' in col_lower:
                        event_col = col
                
                if date_col is None or event_col is None:
                    print(f"Warning: Could not find date and event columns in events CSV.")
                    print(f"Available columns: {event_df.columns.tolist()}")
                    print("Expected columns: 'date' and 'event' (case insensitive)")
                else:
                    # Filter out 'Total' rows from events data as well
                    event_df_filtered = event_df[~event_df[event_col].astype(str).str.lower().str.contains('total', na=False)]
                    
                    # Create event mapping dictionary and dates list
                    for _, row in event_df_filtered.iterrows():
                        if pd.notna(row[date_col]) and pd.notna(row[event_col]):
                            # Convert date to string in YYYY-MM-DD format
                            try:
                                date_obj = pd.to_datetime(row[date_col])
                                date_str = date_obj.strftime('%Y-%m-%d')
                            except:
                                # If parsing fails, try to use as string
                                date_str = str(row[date_col]).strip()
                                
                            event_name = str(row[event_col]).strip()
                            
                            # Skip if event name is 'Total' (case insensitive)
                            if event_name.lower().strip() == 'total':
                                continue
                                
                            event_map[date_str] = event_name
                            
                            if date_str not in dates_list:
                                dates_list.append(date_str)

                    # Sort dates to ensure chronological order
                    dates_list.sort()
                    
                    print(f"Successfully loaded {len(event_map)} date-event mappings")
                    print(f"Date range: {dates_list[0] if dates_list else 'N/A'} to {dates_list[-1] if dates_list else 'N/A'}")
                            
            except Exception as e:
                print(f"Error loading events CSV: {str(e)}")
                
        except Exception as e:
            print(f"Error loading CSV files: {str(e)}")
            return None, {}, []
            
        return input_df, event_map, dates_list

    def execute(self, main_data_csv='plasdb.csv', events_csv='calendar.csv'):
        """Execute the full workflow using two separate CSV files."""
        print("Starting data processing workflow")
        print(f"Main data file: {main_data_csv}")
        print(f"Events data file: {events_csv}")

        try:
            # Load both data and event mapping from CSV files
            input_df, event_map, dates_list = self.load_data_and_events_from_csv(main_data_csv, events_csv)
            
            if input_df is None:
                print("Error: Could not load main data CSV. Cannot proceed.")
                return False
                
            if not dates_list:
                print("Error: No valid dates found in events CSV. Cannot proceed.")
                return False

            print(f"Using {len(dates_list)} dates from events CSV")

            # Find the zero slot column and PCA column
            zeroslot_col = self.find_zeroslot_column(input_df)
            pca_col = self.find_pca_column(input_df)

            # Process PLA data (no rate validation needed for PLA)
            print(f"\nProcessing PLA data for {len(dates_list)} dates...")
            pla_df = self.pla_processor.process_data(input_df, dates_list, event_map)

            # Process MONETISED data (with rate validation)
            print(f"\nProcessing MONETISED data...")
            monetised_df = self.monetised_processor.process_data(input_df, dates_list, event_map, 'SDA')

            # Process MONETISED_ZEROSLOT data (with rate validation)
            print(f"\nProcessing MONETISED_ZEROSLOT data...")
            zeroslot_df = self.zeroslot_processor.process_data(input_df, dates_list, event_map, zeroslot_col)

            # Process PCA data (with rate validation)
            print(f"\nProcessing PCA data...")
            pca_df = self.pca_processor.process_data(input_df, dates_list, event_map, pca_col)

            # Count successful processors
            successful_processors = []
            failed_processors = []
            
            if pla_df is not None:
                successful_processors.append("PLA")
            else:
                failed_processors.append("PLA")
                
            if monetised_df is not None:
                successful_processors.append("MONETISED")
            else:
                failed_processors.append("MONETISED")
                
            if zeroslot_df is not None:
                successful_processors.append("MONETISED_ZEROSLOT")
            else:
                failed_processors.append("MONETISED_ZEROSLOT")
                
            if pca_df is not None:
                successful_processors.append("PCA")
            else:
                failed_processors.append("PCA")

            # Print summary
            print("\n=== PROCESSING SUMMARY ===")
            print(f"Successfully processed: {len(successful_processors)} out of 4 processors")
            if successful_processors:
                print(f"✓ Successful: {', '.join(successful_processors)}")
            if failed_processors:
                print(f"❌ Skipped due to validation failures: {', '.join(failed_processors)}")
            
            if successful_processors:
                print(f"Generated files saved to directory: {self.output_dir}")
                print(f"Date range processed: {dates_list[0]} to {dates_list[-1]}")
                print(f"Total unique events: {len(set(event_map.values()))}")
            
            if failed_processors:
                print(f"\nNote: Skipped processors did not generate CSV files due to validation failures.")
                print(f"Only successful processors created output files in {self.output_dir}")

            # Return True if at least one processor succeeded
            return len(successful_processors) > 0

        except Exception as e:
            print(f"An error occurred: {str(e)}")
            import traceback
            traceback.print_exc()
            return False

def process_data_with_csv_file(main_data_csv='plasdb.csv', events_csv='calendar.csv', output_dir=None):
    """
    Process data using CSV files with automatic path resolution.
    
    Args:
        main_data_csv: Main data CSV file (can be absolute path, relative path, or filename)
        events_csv: Events CSV file (can be absolute path, relative path, or filename)
        output_dir: Output directory (defaults to 'output' in current directory)
    
    Returns:
        bool: True if processing succeeded, False otherwise
    """
    # Initialize workflow manager
    workflow = WorkflowManager(output_dir)

    # Execute the workflow
    return workflow.execute(main_data_csv, events_csv)

if __name__ == "__main__":
    """
    Main entry point - handles command line arguments and file paths automatically.
    
    Usage:
        # Use default files (looks in current directory and 'input' subdirectory)
        python pla.py
        
        # Specify custom files
        python pla.py path/to/main_data.csv path/to/events.csv
        
        # Specify custom files and output directory
        python pla.py path/to/main_data.csv path/to/events.csv path/to/output
    """
    
    # Default values
    main_data_file = 'plasdb.csv'
    events_file = 'calendar.csv'
    output_directory = None
    
    # Parse command line arguments
    if len(sys.argv) >= 2:
        main_data_file = sys.argv[1]
    if len(sys.argv) >= 3:
        events_file = sys.argv[2]
    if len(sys.argv) >= 4:
        output_directory = sys.argv[3]
    
    print("=" * 70)
    print("PLA DATA PROCESSOR - AUTO PATH HANDLING")
    print("=" * 70)
    print(f"\nCurrent working directory: {Path.cwd()}")
    print(f"\nInput files:")
    print(f"  Main data: {main_data_file}")
    print(f"  Events data: {events_file}")
    print(f"  Output directory: {output_directory if output_directory else 'output (default)'}")
    print("\nFile search locations:")
    print("  1. Absolute path (if provided)")
    print("  2. Relative to current directory")
    print("  3. In 'input' subdirectory")
    print("\nExpected CSV file structure:")
    print("  Main data CSV: Contains all required columns (PLA TARGET, Floor Price PLA, etc.)")
    print("  Events CSV: Must have 'date' and 'event' columns (case insensitive)")
    print("  Note: Rows containing 'Total' will be automatically filtered out")
    print("=" * 70)
    print()
    
    success = process_data_with_csv_file(main_data_file, events_file, output_directory)
    
    print("\n" + "=" * 70)
    if success:
        print("✅ DATA PROCESSING WORKFLOW COMPLETED!")
        print("=" * 70)
        print("\nGenerated files:")
        print("  Check the output directory for generated CSV files.")
        print("\nNote: Only sheets that passed validation were generated:")
        print("  - PLA.csv (if PLA processing succeeded)")
        print("  - monetised.csv (if MONETISED rates were uniform)")
        print("  - monetised_zeroslot.csv (if ZEROSLOT rates were uniform)")
        print("  - pca.csv (if PCA rates were uniform)")
    else:
        print("❌ DATA PROCESSING WORKFLOW FAILED")
        print("=" * 70)
        print("\nNo sheets were generated. Check the error messages above.")
        print("\nTroubleshooting:")
        print("1. Ensure both CSV files exist in one of these locations:")
        print("   - Current directory")
        print("   - 'input' subdirectory")
        print("   - Absolute path provided")
        print("2. Verify the events CSV has 'date' and 'event' columns")
        print("3. Check that the main data CSV has all required columns")
        print("4. For MONETISED/ZEROSLOT/PCA: Ensure all floor prices are uniform")
        print("5. Check file permissions and ensure files are not locked")
    print("=" * 70)