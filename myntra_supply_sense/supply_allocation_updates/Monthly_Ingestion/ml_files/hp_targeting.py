import csv
import os
import sys
from pathlib import Path
from dateutil import parser as date_parser

class HPTargetingProcessor:
    def __init__(self, input_dir: str, output_dir: str):
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir)
        self.date_to_event = {}
        self.total_revenue = 0.0

    def load_calendar(self):
        calendar_file = self.input_dir / 'calendar.csv'
        if not calendar_file.exists():
            return

        with open(calendar_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            header = next(reader, None)
            date_col = event_col = None
            for i, col in enumerate(header):
                col_clean = col.strip().lower().replace('\ufeff', '')
                if col_clean == 'date':
                    date_col = i
                elif col_clean == 'event':
                    event_col = i

            if date_col is None or event_col is None:
                return

            for row in reader:
                if len(row) > max(date_col, event_col):
                    date_str = row[date_col].strip()
                    event = row[event_col].strip()
                    if date_str and event:
                        try:
                            date_obj = date_parser.parse(date_str)
                            # formatted_date = date_obj.strftime('%d-%m-%Y')
                            formatted_date = date_obj.strftime('%Y-%m-%d')

                            self.date_to_event[formatted_date] = event
                        except ValueError:
                            continue

    def process_file(self):
        input_file = self.input_dir / 'hp_targeting.csv'
        if not input_file.exists():
            csv_files = list(self.input_dir.glob('*.csv'))
            if csv_files:
                input_file = csv_files[0]
            else:
                print("Error: No CSV files found")
                return False

        with open(input_file, 'r', encoding='utf-8') as f:
            reader = list(csv.reader(f))

        # rate_card = property_val = allocation_bu = None
        # for row in reader:
        #     if len(row) >= 4:
        #         if row[2] == "Rate Card":
        #             try:
        #                 rate_card = int(float(row[3]))
        #             except ValueError:
        #                 pass
        #         elif row[2] == "Property":
        #             property_val = row[3].strip()
        #         elif row[2] == "Allocation":
        #             allocation_bu = row[3].strip()
        # edit
        rate_card = None
        property_val = "HP_TARGETING 1"
        allocation_bu = "PERSONAL CARE"

        for row in reader:
            if len(row) >= 4 and row[2] == "Rate Card":
                try:
                    rate_card = int(float(row[3]))
                except ValueError:
                    pass
        # edit

        if rate_card is None:
            print("Error: Rate Card value missing in the file")
            return False

        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_file = self.output_dir / 'HP_TARGETING.csv'

        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['date', 'event', 'property', 'bu', 'page', 'price_type',
                             'supply', 'allocation', 'impressions', 'rate'])

            for row in reader:
                if len(row) >= 4 and row[0] != "Day" and row[2] not in ["Impressions", "Rate Card", "Revenue", "Allocation", "Property"]:
                    try:
                        date_str = row[1].strip()
                        impressions_str = row[3].strip()

                        if date_str:
                            if not impressions_str:
                                print(f"Error: Impressions missing for date {date_str}")
                                return False

                            date_obj = date_parser.parse(date_str)
                            # formatted_date = date_obj.strftime('%d-%m-%Y')
                            formatted_date = date_obj.strftime('%Y-%m-%d')

                            event = self.date_to_event.get(formatted_date, "")

                            impressions = float(impressions_str)
                            supply = int(impressions * 1_000_000)
                            revenue = rate_card * impressions / 10000

                            self.total_revenue += revenue

                            output_row = [
                                formatted_date, event, property_val, allocation_bu,
                                'HOME', 'CPM', supply, supply, 0, rate_card
                            ]

                            if any(field in [None, '', ' '] for field in output_row):
                                print(f"Error: Incomplete data found in output row: {output_row}")
                                return False

                            writer.writerow(output_row)

                    except (ValueError, IndexError):
                        continue

        return True

    def run(self):
        self.load_calendar()
        if self.process_file():
            print(f"Revenue for HP_TARGETING : {self.total_revenue:.3f} CR")
            return True
        return False

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    input_dir = os.path.join(base_dir, "data", "extract_data", "formatted")
    output_dir = os.path.join(base_dir, "data", "output")

    processor = HPTargetingProcessor(input_dir, output_dir)
    if not processor.run():
        sys.exit(1)

if __name__ == "__main__":
    main()