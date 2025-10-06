#!/usr/bin/env python3
#
# Copyright 2025 Red Hat Inc.
# SPDX-License-Identifier: Apache-2.0
#
"""
AWS RHEL Subscription Cost Calculator

Calculates costs for AWS EC2 instances with Red Hat Enterprise Linux (RHEL) subscriptions.
Filters for instances that have the 'com_redhat_rhel' resource tag.

Performance improvements:
- Reduced memory usage by tracking only min/max dates
- Faster datetime parsing with caching
- Eliminated redundant list storage
"""

import csv
import sys
import os
import argparse
import glob
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from datetime import datetime


def parse_time_interval_fast(time_interval):
    """
    Optimized time interval parsing - only calculates duration.
    """
    if not time_interval or '/' not in time_interval:
        return 1.0, None, None

    try:
        start_str, end_str = time_interval.split('/')
        start_time = datetime.fromisoformat(start_str.replace('Z', '+00:00'))
        end_time = datetime.fromisoformat(end_str.replace('Z', '+00:00'))
        duration_hours = (end_time - start_time).total_seconds() / 3600
        return duration_hours, start_time, end_time
    except (ValueError, AttributeError):
        return 1.0, None, None


def get_csv_files(input_path):
    """
    Get list of CSV files from input path (single file or directory).
    """
    if os.path.isfile(input_path):
        if input_path.lower().endswith('.csv'):
            return [input_path]
        else:
            print(f"Error: {input_path} is not a CSV file.")
            return []
    elif os.path.isdir(input_path):
        csv_files = glob.glob(os.path.join(input_path, "*.csv"))
        if not csv_files:
            print(f"Error: No CSV files found in directory {input_path}")
            return []
        print(f"Found {len(csv_files)} CSV files in directory {input_path}")
        return sorted(csv_files)
    else:
        print(f"Error: {input_path} is not a valid file or directory.")
        return []


def analyze_aws_rhel_costs(csv_file_path):
    """
    Analyze AWS costs for RHEL instances (instances with com_redhat_rhel tag).
    """
    # Define required columns (including RHEL tag for filtering)
    required_columns = {
        'identity/TimeInterval': None,
        'lineItem/LineItemType': None,
        'lineItem/ProductCode': None,
        'lineItem/ResourceId': None,
        'lineItem/UsageAmount': None,
        'product/vcpu': None,
        'resourceTags/user:com_redhat_rhel': None
    }

    valid_line_item_types = {'Usage', 'SavingsPlanCoveredUsage', 'DiscountedUsage'}

    # Optimized data structure - only track what we need
    instance_data = defaultdict(lambda: {
        'total_usage': Decimal('0'),
        'vcpu_count': None,
        'line_item_types': set(),
        'interval_count': 0,
        'min_start_time': None,
        'max_end_time': None
    })

    try:
        with open(csv_file_path, 'r', encoding='utf-8') as file:
            reader = csv.reader(file)
            header = next(reader)

            # Map column names to indices
            for i, column_name in enumerate(header):
                if column_name in required_columns:
                    required_columns[column_name] = i

            # Check required columns (including RHEL tag)
            missing_columns = [col for col, idx in required_columns.items() if idx is None]
            if missing_columns:
                print(f"Error: Missing required columns in CSV: {missing_columns}")
                print("This script requires the 'resourceTags/user:com_redhat_rhel' column to filter RHEL instances.")
                return {}

            # Get RHEL tag column index (now required)
            rhel_tag_col = required_columns['resourceTags/user:com_redhat_rhel']

            print("Column mapping:")
            for col, idx in required_columns.items():
                if col == 'resourceTags/user:com_redhat_rhel':
                    print(f"  {col}: column {idx} (RHEL filter enabled)")
                else:
                    print(f"  {col}: column {idx}")
            print()

            # Process data rows
            row_count = 0
            filtered_count = 0

            for row in reader:
                row_count += 1

                if len(row) < max(required_columns.values()) + 1:
                    continue

                # Extract values
                time_interval = row[required_columns['identity/TimeInterval']]
                line_item_type = row[required_columns['lineItem/LineItemType']]
                product_code = row[required_columns['lineItem/ProductCode']]
                resource_id = row[required_columns['lineItem/ResourceId']]
                usage_amount = row[required_columns['lineItem/UsageAmount']]
                vcpu_str = row[required_columns['product/vcpu']]

                # Extract RHEL tag (required)
                rhel_tag_value = ''
                if len(row) > rhel_tag_col:
                    rhel_tag_value = row[rhel_tag_col]

                # Apply filters
                if (product_code != 'AmazonEC2' or
                    line_item_type not in valid_line_item_types or
                    not vcpu_str or vcpu_str.strip() == '' or
                    not resource_id or resource_id.strip() == ''):
                    continue

                # Apply RHEL tag filter (mandatory)
                if not rhel_tag_value or rhel_tag_value.strip() == '':
                    continue  # Skip instances without com_redhat_rhel tag

                try:
                    usage = Decimal(str(usage_amount)) if usage_amount else Decimal('0')
                    vcpu_count = int(vcpu_str)

                    # Parse time interval efficiently
                    duration_hours, start_time, end_time = parse_time_interval_fast(time_interval)

                    # Update data - only track min/max dates
                    data = instance_data[resource_id]
                    data['total_usage'] += usage * Decimal(str(duration_hours))
                    data['vcpu_count'] = vcpu_count
                    data['line_item_types'].add(line_item_type)
                    data['interval_count'] += 1

                    # Track only min/max times instead of all times
                    if start_time:
                        if data['min_start_time'] is None or start_time < data['min_start_time']:
                            data['min_start_time'] = start_time
                    if end_time:
                        if data['max_end_time'] is None or end_time > data['max_end_time']:
                            data['max_end_time'] = end_time

                    filtered_count += 1

                except (ValueError, TypeError, InvalidOperation) as e:
                    print(f"Warning: Error processing row {row_count + 1}: {e}")
                    continue

            print(f"Processed {row_count} total rows")
            print(f"Found {filtered_count} matching records")
            print(f"Unique instances: {len(instance_data)}")
            print()

    except FileNotFoundError:
        print(f"Error: File '{csv_file_path}' not found.")
        return {}
    except Exception as e:
        print(f"Error reading file: {e}")
        return {}

    return instance_data


def process_multiple_files(csv_files):
    """
    Process multiple CSV files and aggregate instance data.
    """
    aggregated_data = defaultdict(lambda: {
        'total_usage': Decimal('0'),
        'vcpu_count': None,
        'line_item_types': set(),
        'interval_count': 0,
        'min_start_time': None,
        'max_end_time': None
    })

    total_rows = 0
    total_filtered = 0

    for csv_file in csv_files:
        print(f"\nProcessing file: {csv_file}")
        file_data = analyze_aws_rhel_costs(csv_file)

        # Aggregate data from this file
        for instance_id, data in file_data.items():
            agg_data = aggregated_data[instance_id]
            agg_data['total_usage'] += data['total_usage']
            agg_data['vcpu_count'] = data['vcpu_count']  # Should be consistent across files
            agg_data['line_item_types'].update(data['line_item_types'])
            agg_data['interval_count'] += data['interval_count']

            # Update min/max times
            if data['min_start_time']:
                if agg_data['min_start_time'] is None or data['min_start_time'] < agg_data['min_start_time']:
                    agg_data['min_start_time'] = data['min_start_time']
            if data['max_end_time']:
                if agg_data['max_end_time'] is None or data['max_end_time'] > agg_data['max_end_time']:
                    agg_data['max_end_time'] = data['max_end_time']

    print(f"\n=== AGGREGATED RESULTS ===")
    print(f"Total files processed: {len(csv_files)}")
    print(f"Total unique RHEL instances found: {len(aggregated_data)}")

    return dict(aggregated_data)


def write_csv_output_rhel(instance_data, output_file, total_cost_override=None):
    """
    Write CSV output for RHEL instances.
    Uses either rate-based calculation or distributes total_cost_override based on compute percentages.
    """
    cost_rate = Decimal('0.008')

    with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
        writer = csv.writer(csvfile)

        # Update header based on calculation method
        cost_method = 'Distributed_Cost_USD' if total_cost_override else 'Calculated_Cost_USD'
        rate_info = f'Total_Monthly_Cost_{total_cost_override}' if total_cost_override else 'Rate_Used_USD_per_hour_per_vCPU'

        writer.writerow([
            'Instance_ID',
            'Total_Usage_Hours',
            'vCPU_Count',
            cost_method,
            'Compute_Usage_Percentage',
            'Line_Item_Types',
            rate_info,
            'Start_Date',
            'End_Date'
        ])

        # Calculate total compute usage (hours × vCPU) across all instances for percentage calculations
        total_compute_all = sum(data['total_usage'] * data['vcpu_count'] for data in instance_data.values())

        for instance_id, data in sorted(instance_data.items()):
            usage = data['total_usage']
            vcpu_count = data['vcpu_count']
            line_types = ', '.join(sorted(data['line_item_types']))

            start_date = data['min_start_time'].strftime('%Y-%m-%d %H:%M:%S') if data['min_start_time'] else 'N/A'
            end_date = data['max_end_time'].strftime('%Y-%m-%d %H:%M:%S') if data['max_end_time'] else 'N/A'

            # Calculate percentage of total compute usage (hours × vCPU)
            instance_compute = usage * vcpu_count
            usage_percentage = (float(instance_compute) / float(total_compute_all) * 100) if total_compute_all > 0 else 0

            # Calculate cost based on method
            if total_cost_override:
                # Distribute total cost based on compute percentage
                cost = Decimal(str(total_cost_override)) * (Decimal(str(usage_percentage)) / 100)
                rate_value = f'${total_cost_override} total'
            else:
                # Use rate-based calculation
                cost = usage * cost_rate * Decimal(str(vcpu_count))
                rate_value = float(cost_rate)

            writer.writerow([
                instance_id,
                float(usage),
                vcpu_count,
                float(cost),
                round(usage_percentage, 2),
                line_types,
                rate_value,
                start_date,
                end_date
            ])


def calculate_and_display_rhel_costs(instance_data, csv_output_file=None, total_cost_override=None):
    """
    Display cost results for RHEL instances.
    """
    if not instance_data:
        print("No data to process.")
        return

    cost_rate = Decimal('0.008')

    print("RHEL Subscription Cost Analysis Results")
    print("=" * 140)

    if total_cost_override:
        print(f"Distribution Method: Total monthly cost of ${total_cost_override} distributed by compute usage")
    else:
        print(f"Calculation Method: Rate-based at ${cost_rate} per usage unit per vCPU")

    print()
    print(f"{'Instance ID':<20} {'Usage Hrs':<10} {'Compute %':<10} {'vCPU':<6} {'Cost':<12} {'Start Date':<20} {'End Date':<20} {'Intervals':<10}")
    print("-" * 140)

    total_cost = Decimal('0')

    # Calculate total compute usage (hours × vCPU) across all instances for percentage calculations
    total_compute_all = sum(data['total_usage'] * data['vcpu_count'] for data in instance_data.values())

    for instance_id, data in sorted(instance_data.items()):
        usage = data['total_usage']
        vcpu_count = data['vcpu_count']
        interval_count = data['interval_count']

        start_date = data['min_start_time'].strftime('%Y-%m-%d %H:%M') if data['min_start_time'] else 'N/A'
        end_date = data['max_end_time'].strftime('%Y-%m-%d %H:%M') if data['max_end_time'] else 'N/A'

        # Calculate percentage of total compute usage (hours × vCPU)
        instance_compute = usage * vcpu_count
        usage_percentage = (float(instance_compute) / float(total_compute_all) * 100) if total_compute_all > 0 else 0

        # Calculate cost based on method
        if total_cost_override:
            # Distribute total cost based on compute percentage
            cost = Decimal(str(total_cost_override)) * (Decimal(str(usage_percentage)) / 100)
        else:
            # Use rate-based calculation
            cost = usage * cost_rate * Decimal(str(vcpu_count))

        total_cost += cost

        print(f"{instance_id:<20} {usage:<10.1f} {usage_percentage:<10.1f} {vcpu_count:<6} ${cost:<11.2f} {start_date:<20} {end_date:<20} {interval_count:<10}")

    print("-" * 140)

    # Calculate total usage hours for display
    total_usage_hours = sum(data['total_usage'] for data in instance_data.values())
    print(f"{'TOTAL':<20} {total_usage_hours:<10.1f} {'100.0':<10} {'':<6} ${total_cost:<11.2f}")
    print(f"{'Total Compute-Hours':<20} {total_compute_all:<10.1f}")
    print()

    if csv_output_file:
        write_csv_output_rhel(instance_data, csv_output_file, total_cost_override)
        print(f"\nResults exported to: {csv_output_file}")


def main():
    """
    Main entry point for RHEL subscription cost calculator.
    """
    parser = argparse.ArgumentParser(
        description='Calculate costs for AWS EC2 instances with RHEL subscriptions',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Process single file with rate-based calculation
  python subs_cost_calculator.py file.csv

  # Process all CSV files in directory with rate-based calculation
  python subs_cost_calculator.py /path/to/csv/files/

  # Process with total monthly cost distribution
  python subs_cost_calculator.py file.csv --total-cost 1500.00

  # Process directory with total cost and custom output
  python subs_cost_calculator.py /data/ --total-cost 2000 --output my_analysis.csv
        """
    )

    parser.add_argument('input_path',
                       help='CSV file path or directory containing CSV files')
    parser.add_argument('--total-cost', '-t',
                       type=float,
                       help='Total monthly cost to distribute across instances based on compute usage percentage')
    parser.add_argument('--output', '-o',
                       help='Output CSV file name (default: auto-generated based on input)')

    args = parser.parse_args()

    # Get list of CSV files to process
    csv_files = get_csv_files(args.input_path)
    if not csv_files:
        sys.exit(1)

    # Determine output filename
    if args.output:
        output_csv = args.output
    elif len(csv_files) == 1:
        base_name = os.path.splitext(csv_files[0])[0]
        output_csv = f"{base_name}_rhel_cost_analysis.csv"
    else:
        # Multiple files - use directory name or generic name
        if os.path.isdir(args.input_path):
            dir_name = os.path.basename(os.path.normpath(args.input_path))
            output_csv = f"{dir_name}_rhel_cost_analysis.csv"
        else:
            output_csv = "aggregated_rhel_cost_analysis.csv"

    print(f"Analyzing AWS RHEL subscription costs from: {args.input_path}")
    if args.total_cost:
        print(f"Using total monthly cost distribution: ${args.total_cost}")
    print()

    # Process files and get aggregated data
    if len(csv_files) == 1:
        instance_data = analyze_aws_rhel_costs(csv_files[0])
    else:
        instance_data = process_multiple_files(csv_files)

    # Display and export results
    calculate_and_display_rhel_costs(instance_data, output_csv, args.total_cost)


if __name__ == "__main__":
    main()
