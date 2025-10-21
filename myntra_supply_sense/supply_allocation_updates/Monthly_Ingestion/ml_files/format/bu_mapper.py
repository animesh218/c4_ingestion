"""
Business Unit Mapper Module
Handles BU name mapping using Google Sheets URLs or local files as master reference.
"""

import os
import re
import pandas as pd
from typing import Any, Dict, Optional
import requests
from io import StringIO
from .sheet_formatter import CSVPropertyMapper 

class CSVBUMapper(CSVPropertyMapper):
    """
    Maps BU names in CSV files using a reference master sheet.
    Inherits base functionality from CSVPropertyMapper.
    """

    def __init__(self, input_file: str, master_file: str = None, bu_sheet_name: str = "BU Mapping"):
        # Initialize with None for property_mapping to avoid property mapping logic
        self.input_file = input_file
        self.master_file = master_file or input_file
        self.property_sheet_name = bu_sheet_name
        self.property_mapping = None  # Set to None to skip property mapping
        self.df_data = None
        self.replacements_log = []
        self.bu_mapping = {}
        self.bu_column = None  # Will store the name of the BU column
        self.master_gid = "30901106"  # Specific GID for BU mapping sheet
        # Get the workspace root path
        self.input_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
        self.formatted_path = os.path.join(self.input_path, "data", "extract_data", "formatted")

    def load_property_mapping(self) -> bool:
        """Load BU mappings from the master file."""
        try:
            # First try to find the local BU Mapping.csv file
            # Try both with and without .csv extension
            base_name = "BU Mapping"
            local_bu_file = os.path.join(self.formatted_path, f"{base_name}.csv")
            if not os.path.exists(local_bu_file):
                local_bu_file = os.path.join(self.formatted_path, base_name)
            
            if os.path.exists(local_bu_file):
                print("✓ Found local BU mapping file")
                df_mapping = pd.read_csv(local_bu_file)
            else:
                # Fallback to Google Sheets URL with specific GID
                print("⚠️ No local BU mapping file found, fetching from Google Sheets")
                url = self.master_file
                if '?' not in url:
                    url += f'?gid={self.master_gid}'
                elif 'gid=' not in url:
                    url += f'&gid={self.master_gid}'
                    
                df_mapping = self.load_from_google_sheets(url)
            
            required_cols = {"BU NAME", "VOIRO BU NAME"}

            if not required_cols.issubset(df_mapping.columns):
                raise ValueError("Missing required columns in the mapping sheet. Required: 'BU NAME' and 'VOIRO BU NAME'")

            for _, row in df_mapping.iterrows():
                if pd.notna(row["BU NAME"]) and pd.notna(row["VOIRO BU NAME"]):
                    normalized_key = str(row["BU NAME"]).strip()  # Keep original case for BUs
                    self.bu_mapping[normalized_key] = str(row["VOIRO BU NAME"]).strip()

            print(f"✅ Loaded {len(self.bu_mapping)} BU mappings")
            return True

        except Exception as e:
            print(f"❌ Error loading BU mapping: {e}")
            return False

    def find_bu_column(self) -> Optional[str]:
        """Identify the BU column in the dataset."""
        if self.df_data is None:
            try:
                self.df_data = pd.read_csv(self.input_file, dtype=str, na_filter=False)
            except Exception as e:
                print(f"❌ Error reading CSV: {e}")
                return None

        # Define possible BU column names (case-insensitive)
        bu_terms = ['bu', 'business unit', 'business_unit', 'entity_type']
        
        # First try exact column name match
        bu_column_candidates = [col for col in self.df_data.columns 
                              if any(term.lower() == col.lower() for term in bu_terms)]
        
        # If no exact match, try contains match
        if not bu_column_candidates:
            bu_column_candidates = [col for col in self.df_data.columns 
                                  if any(term.lower() in col.lower() for term in bu_terms)]
        
        if bu_column_candidates:
            self.bu_column = bu_column_candidates[0]
            print(f"✓ Found BU column: {self.bu_column}")
            return self.bu_column
            
        # Check if this is an entity validation report
        if 'entity_type' in self.df_data.columns:
            self.bu_column = 'entity_type'
            print(f"✓ Found entity_type column, will process BU entries")
            return self.bu_column
        
        print("⚠️ No BU column found in the dataset")
        return None

    def process_csv_file(self, output_file: str = None) -> str:
        """Process the CSV file for BU mappings."""
        try:
            # Load the CSV file if not already loaded
            if self.df_data is None:
                try:
                    self.df_data = pd.read_csv(self.input_file, dtype=str, na_filter=False)
                except Exception as e:
                    print(f"❌ Error reading CSV file: {e}")
                    return None

            # Find BU column if not already found
            if self.bu_column is None:
                if not self.find_bu_column():
                    print("❌ No BU column found to process")
                    return None

            # Load BU mappings if not already loaded
            if not self.bu_mapping:
                if not self.load_property_mapping():
                    print("❌ Failed to load BU mappings")
                    return None

            # Create a copy of the DataFrame
            df_processed = self.df_data.copy()
            
            # Process BU column
            replacements = 0
            if self.bu_column in df_processed.columns:
                # Iterate through the BU column
                for idx in df_processed.index:
                    value = df_processed.at[idx, self.bu_column]
                    if pd.notna(value):
                        original_value = str(value).strip()
                        if original_value in self.bu_mapping:
                            new_value = self.bu_mapping[original_value]
                            df_processed.at[idx, self.bu_column] = new_value
                            replacements += 1
                            self.replacements_log.append({
                                'row': idx + 1,
                                'column': self.bu_column,
                                'original': original_value,
                                'replacement': new_value,
                                'match_type': 'exact'
                            })

                print(f"✓ Processed {replacements} BU replacements")

            # Save processed file
            if output_file:
                output_file = str(output_file)
            else:
                basename = os.path.splitext(self.input_file)[0]
                output_file = f"{basename}_mapped.csv"

            df_processed.to_csv(output_file, index=False)
            return output_file

        except Exception as e:
            print(f"❌ Error processing CSV file: {e}")
            return None

# class BUProcessorPipeline:
#     """Runs a pipeline to apply BU mapping on a folder."""

#     def __init__(self, input_folder: str, master_file: str, output_folder: str,
#                  bu_sheet_name: str = "BU", **kwargs):
#         self.input_folder = input_folder
#         self.master_file = master_file
#         self.output_folder = output_folder
#         self.bu_sheet_name = bu_sheet_name

class BUProcessorPipeline:
    """Runs a pipeline to apply BU mapping on a folder."""

    def __init__(self, input_folder: str, master_file: str, output_folder: str,
                 bu_sheet_name: str = "BU Mapping", 
                 service_account_file: str = None, **kwargs):  # ADD service_account_file parameter
        self.input_folder = input_folder
        self.master_file = master_file
        self.output_folder = output_folder
        self.bu_sheet_name = bu_sheet_name
        self.service_account_file = service_account_file  # Store it

    def validate_input_files(self) -> bool:
        """Ensure required files exist."""
        if not os.path.exists(self.input_folder):
            print(f"❌ Input folder not found: {self.input_folder}")
            return False
        
        # For Google Sheets URLs, we don't need to check file existence
        mapper = CSVBUMapper("dummy", self.master_file, self.bu_sheet_name)
        if not mapper.is_google_sheets_url(self.master_file):
            if not os.path.exists(self.master_file):
                print(f"❌ Master file not found: {self.master_file}")
                return False
        
        return True

    def process(self) -> bool:
        """Run full pipeline: validation → mapping for each CSV → save"""
        if not self.validate_input_files():
            return False

        csv_files = [f for f in os.listdir(self.input_folder) if f.lower().endswith(".csv")]
        if not csv_files:
            print("❌ No CSV files found in input folder.")
            return False

        print(f"\n📂 Found {len(csv_files)} CSV files to process.")

        for csv_file in csv_files:
            input_path = os.path.join(self.input_folder, csv_file)
            output_mapped_file = os.path.join(self.output_folder, 
                                            f"{os.path.splitext(csv_file)[0]}.csv")

            print(f"\n📑 Processing: {csv_file}")

            mapper = CSVBUMapper(input_path, self.master_file, self.bu_sheet_name)
            if self.service_account_file:
                mapper.service_account_file = self.service_account_file
            mapper.preview_mappings()
            mapper.analyze_csv_content()
            mapped_path = mapper.process_csv_file(output_mapped_file)

            if not mapped_path:
                print(f"❌ Failed BU mapping for: {csv_file}")
                continue

            print(f"✅ Done: {csv_file}")

        print("\n✅ All CSV files processed.")
        return True
