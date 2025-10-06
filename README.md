# aws-rhel-cost-calculator

A standalone utility that processes AWS Cost and Usage Report (CUR) CSV files, filters for RHEL instances, and provides detailed cost analysis with two calculation methods (rate-based or total cost distribution).

## Features

- Processes single CSV files or entire directories of AWS CUR data
- Filters for EC2 instances with Red Hat Enterprise Linux (RHEL) subscriptions using the `com_redhat_rhel` resource tag
- Provides two cost calculation methods:
  - **Rate-based calculation**: Uses a fixed rate per vCPU hour
  - **Cost distribution**: Distributes a total monthly cost based on compute usage percentage
- Exports detailed results to CSV format
- Handles multiple files with aggregated reporting

## Usage

### Basic Usage

```bash
# Process a single CSV file
python subs_cost_calculator.py file.csv

# Process all CSV files in a directory
python subs_cost_calculator.py /path/to/csv/files/
```

### Cost Calculation Methods

#### Recommended: Cost Distribution Method

The **cost distribution method** is recommended for most use cases as it provides more accurate cost allocation based on actual usage patterns:

```bash
# Distribute a total monthly cost of $1500 across instances based on compute usage
python subs_cost_calculator.py file.csv --total-cost 1500.00

# Process multiple files with cost distribution
python subs_cost_calculator.py /data/ --total-cost 2000 --output my_analysis.csv
```

**Why cost distribution is recommended:**
- Provides proportional cost allocation based on actual compute usage (hours × vCPU)
- More accurate representation of resource consumption
- Better for budgeting and cost allocation across teams/projects
- Accounts for varying instance sizes and usage patterns
- Accounts for special rates or discounts provided by Red Hat

#### Rate-Based Calculation

The rate-based method uses a fixed rate of $0.008 per vCPU hour:

```bash
# Use default rate-based calculation
python subs_cost_calculator.py file.csv
```

### Command Line Options

- `input_path`: CSV file path or directory containing CSV files
- `--total-cost, -t`: Total monthly cost to distribute across instances (recommended method)
- `--output, -o`: Custom output CSV file name (default: auto-generated)

### Output

The script generates:
- Console output with detailed cost analysis
- CSV file with instance-level breakdown including:
  - Instance ID and usage hours
  - vCPU count and compute usage percentage
  - Calculated costs
  - Date ranges and line item types

### Requirements

- Python 3.6+
- AWS CUR CSV files with the following required columns:
  - `identity/TimeInterval`
  - `lineItem/LineItemType`
  - `lineItem/ProductCode`
  - `lineItem/ResourceId`
  - `lineItem/UsageAmount`
  - `product/vcpu`
  - `resourceTags/user:com_redhat_rhel` (for RHEL filtering)

