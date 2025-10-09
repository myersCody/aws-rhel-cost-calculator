#!/usr/bin/env python3
#
# Copyright 2025 Red Hat Inc.
# SPDX-License-Identifier: Apache-2.0
#

"""
AWS RHEL Subscription Cost Calculator - Large File Optimized

Specifically designed for processing large enterprise AWS CUR files.
Assumes customer files are always large and uses chunked processing for:
- Constant memory usage regardless of file size
- Support for GB-sized files and millions of rows
- Memory-efficient pandas operations with progress tracking
"""

import pandas as pd
import numpy as np
import argparse
import os
import glob
import time
from decimal import Decimal
import gc
import sys

RHEL_TAG_KEY = 'com_redhat_rhel'

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
    print("Note: Install psutil for memory monitoring: pip install psutil")


def get_memory_usage():
    """Get current memory usage in MB."""
    if HAS_PSUTIL:
        process = psutil.Process(os.getpid())
        return process.memory_info().rss / 1024 / 1024
    return 0


def get_csv_files(input_path):
    """Get list of CSV files from input path."""
    if os.path.isfile(input_path):
        return [input_path] if input_path.lower().endswith('.csv') else []
    elif os.path.isdir(input_path):
        csv_files = glob.glob(os.path.join(input_path, "*.csv"))
        return sorted(csv_files) if csv_files else []
    return []


def get_file_info(csv_files):
    """
    Get basic file information for large file processing.
    """
    file_info = []
    total_size_mb = 0

    for csv_file in csv_files:
        try:
            size_bytes = os.path.getsize(csv_file)
            size_mb = size_bytes / (1024 * 1024)
            total_size_mb += size_mb

            # Estimate rows (rough: 1KB per row average for CUR files)
            estimated_rows = int(size_bytes / 1024)

            file_info.append({
                'file': csv_file,
                'size_mb': size_mb,
                'estimated_rows': estimated_rows
            })
        except OSError:
            continue

    return file_info, total_size_mb


def process_large_csv_chunked(csv_file, chunk_size=50000):
    """
    Process very large CSV files in chunks to manage memory.
    """
    print(f"  Processing {csv_file} in chunks of {chunk_size:,} rows...")

    required_columns = [
        'identity/TimeInterval',
        'lineItem/LineItemType',
        'lineItem/ProductCode',
        'lineItem/ResourceId',
        'lineItem/UsageAmount',
        'product/vcpu',
        f'resourceTags/user:{RHEL_TAG_KEY}'
    ]

    valid_line_item_types = {'Usage', 'SavingsPlanCoveredUsage', 'DiscountedUsage'}
    instance_aggregates = {}

    try:
        chunk_num = 0
        rows_processed = 0

        for chunk in pd.read_csv(csv_file, chunksize=chunk_size, low_memory=False,
                                 usecols=lambda x: x in required_columns):
            chunk_num += 1
            rows_processed += len(chunk)

            if chunk_num % 10 == 0:  # Progress update every 10 chunks
                print(f"    Processed {rows_processed:,} rows ({get_memory_usage():.1f} MB memory)")

            # Filter chunk
            filtered_chunk = chunk[
                (chunk['lineItem/ProductCode'] == 'AmazonEC2') &
                (chunk['lineItem/LineItemType'].isin(valid_line_item_types)) &
                (chunk['product/vcpu'].notna()) &
                (chunk['product/vcpu'] != '') &
                (chunk['lineItem/ResourceId'].notna()) &
                (chunk['lineItem/ResourceId'] != '') &
                (chunk[f'resourceTags/user:{RHEL_TAG_KEY}'].notna()) &
                (chunk[f'resourceTags/user:{RHEL_TAG_KEY}'] != '')
            ].copy()

            if filtered_chunk.empty:
                continue

            # Convert data types efficiently
            filtered_chunk['lineItem/UsageAmount'] = pd.to_numeric(
                filtered_chunk['lineItem/UsageAmount'], errors='coerce'
            )
            filtered_chunk['product/vcpu'] = pd.to_numeric(
                filtered_chunk['product/vcpu'], errors='coerce'
            )

            # Parse time intervals
            time_split = filtered_chunk['identity/TimeInterval'].str.split('/', expand=True)
            filtered_chunk['start_time'] = pd.to_datetime(
                time_split[0].str.replace('Z', '+00:00'), errors='coerce'
            )
            filtered_chunk['end_time'] = pd.to_datetime(
                time_split[1].str.replace('Z', '+00:00'), errors='coerce'
            )
            filtered_chunk['duration_hours'] = (
                (filtered_chunk['end_time'] - filtered_chunk['start_time']).dt.total_seconds() / 3600
            )

            # Calculate usage hours
            filtered_chunk['usage_hours'] = (
                filtered_chunk['lineItem/UsageAmount'] * filtered_chunk['duration_hours']
            )

            # Aggregate by instance for this chunk
            chunk_aggregates = filtered_chunk.groupby('lineItem/ResourceId').agg({
                'usage_hours': 'sum',
                'product/vcpu': lambda x: x.iloc[0],  # For now, use first value - we'll calculate weighted average later
                'lineItem/LineItemType': lambda x: set(x),
                'start_time': 'min',
                'end_time': 'max',
                'lineItem/UsageAmount': 'count'
            })

            # Calculate weighted vCPU average for each instance after aggregation
            for instance_id in chunk_aggregates.index:
                instance_data = filtered_chunk[filtered_chunk['lineItem/ResourceId'] == instance_id]
                total_usage_hours = instance_data['usage_hours'].sum()
                if total_usage_hours > 0:
                    weighted_sum = (instance_data['product/vcpu'] * instance_data['usage_hours']).sum()
                    chunk_aggregates.loc[instance_id, 'product/vcpu'] = float(weighted_sum / total_usage_hours)

            # Merge with overall aggregates
            for instance_id, row in chunk_aggregates.iterrows():
                if instance_id not in instance_aggregates:
                    instance_aggregates[instance_id] = {
                        'usage_hours': 0,
                        'vcpu_count': row['product/vcpu'],
                        'line_item_types': set(),
                        'min_start_time': row['start_time'],
                        'max_end_time': row['end_time'],
                        'interval_count': 0
                    }

                agg = instance_aggregates[instance_id]

                # Calculate new weighted average vCPU when merging chunks
                old_usage_hours = agg['usage_hours']
                new_usage_hours = row['usage_hours']
                total_usage_hours = old_usage_hours + new_usage_hours

                if total_usage_hours > 0:
                    existing_weighted_vcpu = agg['vcpu_count'] * old_usage_hours
                    new_weighted_vcpu = row['product/vcpu'] * new_usage_hours
                    agg['vcpu_count'] = (existing_weighted_vcpu + new_weighted_vcpu) / total_usage_hours

                agg['usage_hours'] = total_usage_hours
                agg['line_item_types'].update(row['lineItem/LineItemType'])
                agg['interval_count'] += row['lineItem/UsageAmount']

                if row['start_time'] and (not agg['min_start_time'] or row['start_time'] < agg['min_start_time']):
                    agg['min_start_time'] = row['start_time']
                if row['end_time'] and (not agg['max_end_time'] or row['end_time'] > agg['max_end_time']):
                    agg['max_end_time'] = row['end_time']

            # Force garbage collection
            del filtered_chunk
            gc.collect()

        print(f"  Completed: {rows_processed:,} total rows processed")
        return instance_aggregates

    except Exception as e:
        print(f"  Error processing {csv_file}: {e}")
        return {}


def process_csv_files_large(csv_files, total_cost_override=None, chunk_size=50000):
    """
    Optimized processing for large enterprise AWS CUR files using chunked processing.
    """
    print("Processing large AWS CUR files using chunked processing...")

    file_info, total_size_mb = get_file_info(csv_files)

    print(f"Files to process: {len(csv_files)}")
    print(f"Total data size: {total_size_mb:.1f} MB")
    if HAS_PSUTIL:
        print(f"Available memory: {psutil.virtual_memory().available / (1024 * 1024):.1f} MB")
    print(f"Chunk size: {chunk_size:,} rows")
    print()

    all_instance_data = {}

    for i, file_data in enumerate(file_info):
        csv_file = file_data['file']
        size_mb = file_data['size_mb']
        estimated_rows = file_data['estimated_rows']

        print(f"Processing file {i+1}/{len(file_info)}: {os.path.basename(csv_file)}")
        print(f"  Size: {size_mb:.1f} MB, Estimated rows: {estimated_rows:,}")

        start_time = time.time()

        # Always use chunked processing for large files
        file_data = process_large_csv_chunked(csv_file, chunk_size)

        processing_time = time.time() - start_time
        print(f"  Completed in {processing_time:.2f}s ({len(file_data)} instances found)")

        # Merge with overall results
        for instance_id, data in file_data.items():
            if instance_id not in all_instance_data:
                all_instance_data[instance_id] = data.copy()
            else:
                # Aggregate across files - recalculate weighted vCPU average
                existing = all_instance_data[instance_id]
                total_usage_hours = existing['usage_hours'] + data['usage_hours']

                # Calculate new weighted average vCPU
                if total_usage_hours > 0:
                    existing_weighted_vcpu = existing['vcpu_count'] * existing['usage_hours']
                    new_weighted_vcpu = data['vcpu_count'] * data['usage_hours']
                    existing['vcpu_count'] = (existing_weighted_vcpu + new_weighted_vcpu) / total_usage_hours

                existing['usage_hours'] = total_usage_hours
                existing['line_item_types'].update(data['line_item_types'])
                existing['interval_count'] += data['interval_count']

                if data['min_start_time'] and (not existing['min_start_time'] or
                                             data['min_start_time'] < existing['min_start_time']):
                    existing['min_start_time'] = data['min_start_time']
                if data['max_end_time'] and (not existing['max_end_time'] or
                                           data['max_end_time'] > existing['max_end_time']):
                    existing['max_end_time'] = data['max_end_time']

        if HAS_PSUTIL:
            print(f"  Memory usage: {get_memory_usage():.1f} MB")
        print()

    # Convert to DataFrame for final processing
    if not all_instance_data:
        print("No RHEL instances found!")
        return pd.DataFrame()

    print("Generating final results...")

    # Convert to DataFrame
    df_data = []
    for instance_id, data in all_instance_data.items():
        df_data.append({
            'Instance_ID': instance_id,
            'Total_Usage_Hours': data['usage_hours'],
            'vCPU_Count_Weighted': data['vcpu_count'],
            'Line_Item_Types': ', '.join(sorted(data['line_item_types'])),
            'Start_Date': data['min_start_time'].strftime('%Y-%m-%d %H:%M:%S') if data['min_start_time'] else 'N/A',
            'End_Date': data['max_end_time'].strftime('%Y-%m-%d %H:%M:%S') if data['max_end_time'] else 'N/A',
            'Interval_Count': data['interval_count']
        })

    results_df = pd.DataFrame(df_data).set_index('Instance_ID')

    # Calculate compute usage and percentages
    results_df['Compute_Hours'] = results_df['Total_Usage_Hours'] * results_df['vCPU_Count_Weighted']
    total_compute_hours = results_df['Compute_Hours'].sum()
    results_df['Compute_Usage_Percentage'] = (results_df['Compute_Hours'] / total_compute_hours * 100)

    # Calculate costs
    if total_cost_override:
        results_df['Cost_USD'] = (total_cost_override * results_df['Compute_Usage_Percentage'] / 100)
        cost_method = f"Total cost ${total_cost_override:,.2f} distributed"
    else:
        rate = 0.008
        results_df['Cost_USD'] = (results_df['Total_Usage_Hours'] * results_df['vCPU_Count_Weighted'] * rate)
        cost_method = f"Rate-based at ${rate}/hr/vCPU"

    # Display results
    print(f"{'='*100}")
    print(f"RHEL Subscription Cost Analysis Results")
    print(f"{'='*100}")
    print(f"Calculation method: {cost_method}")
    print(f"Total RHEL instances: {len(results_df):,}")
    print(f"Total usage hours: {results_df['Total_Usage_Hours'].sum():,.1f}")
    print(f"Total compute-hours: {total_compute_hours:,.1f}")
    print(f"Total cost: ${results_df['Cost_USD'].sum():,.2f}")
    if HAS_PSUTIL:
        print(f"Peak memory usage: {get_memory_usage():.1f} MB")

    return results_df.sort_values('Cost_USD', ascending=False)





def main():
    """Main entry point for large file optimized processing."""
    parser = argparse.ArgumentParser(
        description='AWS RHEL Cost Calculator - Large File Optimized',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Large File Optimizations:
- Chunked processing for memory-efficient handling of GB-sized files
- Constant memory usage regardless of file size
- Real-time memory monitoring and optimization
- Support for unlimited file sizes
- Progress tracking for long-running operations
- Optimized for enterprise AWS CUR files

Examples:
  # Process large files with chunked processing
  python subs_cost_calculator_optimized.py /data/aws-cur-files/

  # Process with total cost distribution
  python subs_cost_calculator_optimized.py large-file.csv --total-cost 50000

  # Custom chunk size for memory optimization
  python subs_cost_calculator_optimized.py files/ --chunk-size 25000
        """
    )

    parser.add_argument('input_path', help='CSV file or directory path')
    parser.add_argument('--total-cost', '-t', type=float,
                       help='Total monthly cost to distribute')
    parser.add_argument('--output', '-o', help='Output CSV filename')
    parser.add_argument('--chunk-size', type=int, default=50000,
                       help='Chunk size for processing (default: 50000 rows)')

    args = parser.parse_args()

    print(f"AWS RHEL Cost Calculator")
    if HAS_PSUTIL:
        total_gb = psutil.virtual_memory().total / (1024**3)
        available_gb = psutil.virtual_memory().available / (1024**3)
        print(f"System: {total_gb:.1f} GB total RAM, {available_gb:.1f} GB available")
    print()

    # Get CSV files
    csv_files = get_csv_files(args.input_path)
    if not csv_files:
        print("No CSV files found!")
        return

    # Process files
    start_time = time.time()
    results = process_csv_files_large(csv_files, args.total_cost, args.chunk_size)
    processing_time = time.time() - start_time

    if not results.empty:
        # Display summary
        print(f"\nTop 10 instances by cost:")
        display_cols = ['Total_Usage_Hours', 'vCPU_Count_Weighted', 'Compute_Usage_Percentage', 'Cost_USD']
        print(results[display_cols].head(10).to_string(float_format=lambda x: f'{x:,.2f}'))

        # Export results
        if args.output:
            output_file = args.output
        else:
            output_file = "rhel_cost_analysis.csv"

        results.to_csv(output_file)
        print(f"\nResults exported to: {output_file}")
        print(f"File size: {os.path.getsize(output_file) / (1024*1024):.1f} MB")

    print(f"\nTotal processing time: {processing_time/60:.1f} minutes")

    # Calculate performance metrics
    file_info, total_size_mb = get_file_info(csv_files)
    total_estimated_rows = sum(f['estimated_rows'] for f in file_info)
    if processing_time > 0:
        print(f"Performance: {total_estimated_rows / processing_time / 1000:.1f}K rows/second")
        print(f"Throughput: {total_size_mb / processing_time:.1f} MB/second")


if __name__ == "__main__":
    main()
