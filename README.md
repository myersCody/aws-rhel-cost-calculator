# aws-rhel-cost-calculator

A high-performance, memory-optimized utility designed for processing large enterprise AWS Cost and Usage Report (CUR) CSV files. Filters for RHEL instances and provides detailed cost analysis with two calculation methods (rate-based or total cost distribution). Specifically optimized for GB-sized files and millions of rows using chunked processing.

## Features

### Core Functionality
- Processes single CSV files or entire directories of AWS CUR data
- Filters for EC2 instances with Red Hat Enterprise Linux (RHEL) subscriptions using a configurable resource tag (default: `com_redhat_rhel`)
- Provides two cost calculation methods:
  - **Rate-based calculation**: Uses a fixed rate per vCPU hour
  - **Cost distribution**: Distributes a total monthly cost based on compute usage percentage
- Exports detailed results to CSV format
- Handles multiple files with aggregated reporting

### Performance & Memory Optimizations
- **Chunked Processing**: Processes files in configurable chunks (default: 50,000 rows) for constant memory usage
- **Memory Management**: Automatic garbage collection and memory monitoring
- **Large File Support**: Designed for GB-sized files and millions of rows
- **Progress Tracking**: Real-time progress updates during long-running operations
- **Performance Metrics**: Reports processing speed and throughput statistics
- **Memory Monitoring**: Optional psutil integration for memory usage tracking
- **Weighted vCPU Calculation**: Accurate vCPU averaging across usage periods

## Usage

### Basic Usage

```bash
# Process a single CSV file
python aws_rhel_cost_calculator.py file.csv

# Process all CSV files in a directory
python aws_rhel_cost_calculator.py /path/to/csv/files/

# Process large files with custom chunk size for memory optimization
python aws_rhel_cost_calculator.py large-file.csv --chunk-size 25000
```

### Cost Calculation Methods

#### Recommended: Cost Distribution Method

The **cost distribution method** is recommended for most use cases as it provides more accurate cost allocation based on actual usage patterns:

```bash
# Distribute a total monthly cost of $1500 across instances based on compute usage
python aws_rhel_cost_calculator.py file.csv --total-cost 1500.00

# Process multiple files with cost distribution
python aws_rhel_cost_calculator.py /data/ --total-cost 2000 --output my_analysis.csv

# Process large enterprise files with cost distribution and custom chunk size
python aws_rhel_cost_calculator.py /data/aws-cur-files/ --total-cost 50000 --chunk-size 100000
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
python aws_rhel_cost_calculator.py file.csv

# Process large files with rate-based calculation and memory optimization
python aws_rhel_cost_calculator.py large-file.csv --chunk-size 75000
```

### Command Line Options

- `input_path`: CSV file path or directory containing CSV files
- `--total-cost, -t`: Total monthly cost to distribute across instances (recommended method)
- `--output, -o`: Custom output CSV file name (default: auto-generated)
- `--chunk-size`: Chunk size for processing large files (default: 50,000 rows)
  - Smaller chunks = lower memory usage, slower processing
  - Larger chunks = higher memory usage, faster processing
  - Recommended: 25,000-100,000 depending on available memory

### Output

The script generates:
- **Console output** with detailed cost analysis including:
  - Processing progress and memory usage (if psutil available)
  - Performance metrics (rows/second, MB/second throughput)
  - Total processing time and system information
  - Top 10 instances by cost summary
- **CSV file** with instance-level breakdown including:
  - Instance ID and usage hours
  - Weighted vCPU count and compute usage percentage
  - Calculated costs
  - Date ranges and line item types
  - Interval count for data validation

### Requirements

#### System Requirements
- **Python 3.6+**
- **Memory**: Minimum 4GB RAM recommended for large files
- **Storage**: Sufficient disk space for output CSV files

#### Python Dependencies
- **pandas**: Data processing and analysis
- **numpy**: Numerical computations
- **psutil** (optional): Memory monitoring and system information
  ```bash
  pip install psutil  # For enhanced memory monitoring
  ```

#### AWS CUR File Requirements
AWS CUR CSV files must contain the following required columns:
- `identity/TimeInterval`
- `lineItem/LineItemType`
- `lineItem/ProductCode`
- `lineItem/ResourceId`
- `lineItem/UsageAmount`
- `product/vcpu`
- `resourceTags/user:com_redhat_rhel` (for RHEL filtering)

#### RHEL Tag Configuration
The script uses a configurable `RHEL_TAG_KEY` variable (default: `com_redhat_rhel`) to identify RHEL instances in your AWS environment.

1. **Default Tag Key**: The script looks for the `com_redhat_rhel` tag by default, which is the standard Red Hat Cost Management tagging for ELS support.

2. **Tag Value**: The script only checks for the presence of the tag, not its specific value. However, if you plan to use Red Hat Cost Management, set the value to match your RHEL version:
   - Use `7` for RHEL 7.x instances
   - Use `8` for RHEL 8.x instances
   - Use `9` for RHEL 9.x instances

3. **Apply the tag** to your EC2 instances:
   ```bash
   # Example: Tag an instance using default key (any value works for this script)
   aws ec2 create-tags --resources i-1234567890abcdef0 --tags Key=com_redhat_rhel,Value=8

   # Example: Tag an instance with custom key to avoid double-billing
   aws ec2 create-tags --resources i-1234567890abcdef0 --tags Key=my_rhel_tag,Value=any_value
   ```

4. **Avoiding Double-Billing**:
   - **If you are currently using host metering**: It is recommended to use a different tag key than `com_redhat_rhel` to avoid double-billing if you ever decide to use Red Hat Cost Management as well.
   - **If you plan to use Red Hat Cost Management**: Use the default `com_redhat_rhel` tag key.
   - **To use a custom tag key**: Modify the `RHEL_TAG_KEY` variable at the top of the script to match your custom tag name.


For detailed information on AWS resource tagging, see the [Red Hat Cost Management Service documentation](https://docs.redhat.com/en/documentation/cost_management_service/1-latest/html-single/managing_cost_data_using_tagging/index#adding-tags-to-an-AWS-resource_configuring-tags-int).

#### Performance Recommendations
- **Small files (< 100MB)**: Default chunk size (50,000 rows)
- **Medium files (100MB - 1GB)**: Chunk size 25,000-50,000 rows
- **Large files (> 1GB)**: Chunk size 10,000-25,000 rows
- **Enterprise files (> 5GB)**: Chunk size 5,000-10,000 rows

## Enterprise Features

### Large File Processing
This version is specifically optimized for enterprise environments with large AWS CUR files:
- **Memory Efficiency**: Constant memory usage regardless of file size
- **Scalability**: Handles files with millions of rows and GB of data
- **Progress Tracking**: Real-time updates during long processing operations
- **Error Handling**: Robust error handling for corrupted or malformed data

### Performance Monitoring
- **Memory Usage**: Real-time memory consumption tracking (with psutil)
- **Processing Speed**: Rows per second and MB per second throughput metrics
- **System Information**: Available memory and system resource reporting
- **Processing Time**: Detailed timing information for performance analysis

### Data Accuracy
- **Weighted vCPU Calculation**: Accurate vCPU averaging across varying usage periods
- **Multi-file Aggregation**: Proper aggregation when processing multiple files
- **Data Validation**: Interval counting and data integrity checks
- **Precision**: Decimal precision for financial calculations

