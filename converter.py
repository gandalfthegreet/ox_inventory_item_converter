import os
import re
import sys
import json
import logging
import shutil

class ConverterError(Exception):
    """Custom exception for converter errors"""
    pass

class ConversionStats:
    """Track conversion statistics"""

    def __init__(self):
        self.total_items = 0
        self.qb_items = 0
        self.qs_items = 0
        self.ox_items = 0
        self.sql_items = 0
        self.failed_parses = 0
        self.duplicates = 0
        self.duplicate_items = []
        self.failed_lines = []

    def print_stats(self):
        """Print conversion statistics"""
        print("\nConversion Statistics:")
        print(f"  Total items: {self.total_items}")
        print(f"  QB format: {self.qb_items}")
        print(f"  QS format: {self.qs_items}")
        print(f"  OX format: {self.ox_items}")
        print(f"  SQL format: {self.sql_items}")
        print(f"  Failed parses: {self.failed_parses}")
        print(f"  Duplicates removed: {self.duplicates}")

def quote_type_for_key(key):
    # Simple: if key has double quote, use single, else double? But better, since Lua allows.
    # Use single quotes as default, or check if key has '
    if "'" in key:
        return '"'  # escape or use double
    else:
        return "'"

def compact_item_block(block):
    """
    Compacts a single item block to one line if it contains newlines.
    """
    # Strip leading whitespace to normalize indentation
    block_stripped = block.lstrip()

    # Extract key and content from stripped block
    match = re.match(r'\[\s*["\']([^"\']+)["\']\s*\]\s*=\s*\{(.*)\}', block_stripped, re.DOTALL)
    if not match:
        return block  # if not matching, return as is

    item_name = match.group(1)
    block_content = match.group(2)

    # Only process if there are newlines (indicating multi-line format)
    if '\n' in block_stripped:
        # Remove newlines and extra whitespace, but preserve spaces around =
        compacted_content = re.sub(r'\s*,\s*', ', ', block_content)
        compacted_content = re.sub(r'\s*=\s*', ' = ', compacted_content)
        compacted_content = re.sub(r'\s+', ' ', compacted_content.strip())

        # Use consistent quotes
        quote = "'"
        return f"    [{quote}{item_name}{quote}] = {{ {compacted_content} }}"
    else:
        # Return unchanged if already single line, but normalize to 4 spaces
        return f"    {block_stripped}"

def compact_lua_blocks(content, backup=False):
    """
    Compacts multi-line Lua table blocks in content to single lines, handling nested tables.
    Returns the compacted content.
    """
    # Find all item blocks by scanning for starts and matching braces
    new_content = ''
    last_pos = 0
    start_pattern = r'\[\s*["\']([^"\']+)["\']\s*\]\s*=\s*\{'
    pos = 0

    while pos < len(content):
        # Find next item start
        start_match = re.search(start_pattern, content[pos:])
        if not start_match:
            # No more items, copy rest
            new_content += content[pos:]
            break

        item_start_pos = pos + start_match.start()
        # Copy content before this block, stripping trailing spaces to avoid extra indentation
        if item_start_pos > pos:
            separator = content[pos:item_start_pos].rstrip(' \t')
            new_content += separator

        # Find the matching closing brace
        brace_pos = pos + start_match.end() - 1  # position after the initial {
        level = 1  # starting after {
        while brace_pos < len(content) and level > 0:
            brace_pos += 1
            if content[brace_pos] == '{':
                level += 1
            elif content[brace_pos] == '}':
                level -= 1

        if level > 0:
            print(f"Error: Unmatched braces in content")
            return content

        item_end_pos = brace_pos + 1  # include the }

        # Extract the item block
        item_block = content[item_start_pos:item_end_pos]
        # Compact it
        compacted_block = compact_item_block(item_block)
        new_content += compacted_block

        pos = item_end_pos

    return new_content

def parse_item_line(line):
    """Parse a single item line (QB, OX, or SQL format) into a dictionary."""
    line = line.strip()
    if not line:
        return None, None, None

    # Try SQL INSERT format first: INSERT INTO `items` VALUES ('item', 'Label', weight, ...);
    # Handle both single and multiple VALUES formats
    sql_match = re.match(r"INSERT\s+INTO\s+`items`\s*\([^)]*\)\s*VALUES\s*\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*(\d+)\s*(?:,\s*\d+\s*,\s*\d+\s*)?\)\s*;", line, re.IGNORECASE)
    if sql_match:
        item_key = sql_match.group(1)
        label = sql_match.group(2)
        weight = int(sql_match.group(3))
        # rare and can_remove are ignored for OX conversion

        properties = {
            'name': item_key,
            'label': label,
            'weight': weight
        }
        return item_key, properties, 'sql'

    # Try unquoted QB format: item_name = { name = 'item_name', label = 'Label', ... }
    unquoted_match = re.match(r'\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*\{(.+)\},?\s*$', line)
    if unquoted_match:
        item_key = unquoted_match.group(1)
        properties_str = unquoted_match.group(2)

        # Parse properties
        properties = {}
        # Split by key = value patterns
        prop_matches = re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*([^,]+)', properties_str)

        for key, value in prop_matches:
            value = value.strip()
            if value == 'nil':
                properties[key] = None
            elif value in ['true', 'false']:
                properties[key] = value == 'true'
            elif value.startswith("'") and value.endswith("'"):
                properties[key] = value[1:-1]
            elif value.startswith('"') and value.endswith('"'):
                properties[key] = value[1:-1].replace('\\"', '"')
            elif value.isdigit():
                properties[key] = int(value)
            elif '.' in value and value.replace('.', '').isdigit():
                properties[key] = float(value)
            else:
                properties[key] = value

        return item_key, properties, 'qb_unquoted'

    # Try QB format: ["item"] or ['item'] = {["key"] = value, ...}
    qb_match = re.match(r'\s*\[[\'"]([^\'"]+)[\'"]\]\s*=\s*\{(.+)\},?\s*$', line)
    if qb_match:
        item_key = qb_match.group(1)
        properties_str = qb_match.group(2)

        # Check if this is actually QB format (has bracketed keys)
        if not re.search(r'\["[^"]+"\]\s*=', properties_str) and not re.search(r'\[\'[^\']+\'\]\s*=', properties_str):
            # Not QB format, skip
            pass
        else:
            # Parse QB properties
            properties = {}
            parts = re.split(r'\[[\'"]([^\'"]+)[\'"]\]\s*=\s*', properties_str)
            for i in range(1, len(parts), 2):
                key = parts[i]
                value_part = parts[i+1]

                value_match = re.match(r'^\s*("[^"]*"|\{[^}]*\}|[^,}]*(?:\([^)]*\))?[^,}]*)\s*(?:,|\})?', value_part)
                if value_match:
                    value = value_match.group(1).strip()
                else:
                    value = re.split(r'\s*(?:,|\})', value_part)[0].strip()

                if value == 'nil':
                    properties[key] = None
                elif value in ['true', 'false']:
                    properties[key] = value == 'true'
                elif value.startswith('"') and value.endswith('"'):
                    properties[key] = value[1:-1].replace('\\"', '"')
                elif value.isdigit():
                    properties[key] = int(value)
                elif '.' in value and value.replace('.', '').isdigit():
                    properties[key] = float(value)
                else:
                    properties[key] = value

            if properties:  # Only return if we parsed some properties
                return item_key, properties, 'qb'

    # Try single-line OX format: ["item"] or ['item'] = {key = value, ...}
    ox_single_match = re.match(r'\s*\[[\'"]([^\'"]+)[\'"]\]\s*=\s*\{(.+)\},?\s*$', line)
    if ox_single_match and not re.search(r'\["[^"]+"\]\s*=', ox_single_match.group(2)) and not re.search(r'\[\'[^\']+\'\]\s*=', ox_single_match.group(2)):
        # Single-line OX format (no bracketed keys in properties)
        item_key = ox_single_match.group(1)
        properties_str = ox_single_match.group(2)

        # Parse OX properties (unbracketed)
        properties = {}
        # Split by key = value patterns, handling nested braces
        parts = re.split(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*', properties_str)
        for i in range(1, len(parts), 2):
            key = parts[i]
            value_part = parts[i+1]

            # Find the end of this value (before next key = or end)
            next_key_match = re.search(r'[a-zA-Z_][a-zA-Z0-9_]*\s*=', value_part)
            if next_key_match:
                value_str = value_part[:next_key_match.start()].strip().rstrip(',')
            else:
                value_str = value_part.strip().rstrip(',')

            if value_str == 'nil':
                properties[key] = None
            elif value_str in ['true', 'false']:
                properties[key] = value_str == 'true'
            elif value_str.startswith('"') and value_str.endswith('"'):
                properties[key] = value_str[1:-1]
            elif value_str.isdigit():
                properties[key] = int(value_str)
            elif '.' in value_str and value_str.replace('.', '').isdigit():
                properties[key] = float(value_str)
            elif value_str.startswith('{'):
                properties[key] = value_str
            else:
                properties[key] = value_str

        return item_key, properties, 'ox'

    # Try OX format: ["item"] = { key = value, ... }
    ox_match = re.match(r'\s*\["([^"]+)"]\s*=\s*\{\s*$', line)
    if ox_match:
        # Multi-line OX item, need to parse until closing }
        item_key = ox_match.group(1)
        properties = {}
        # For now, skip multi-line parsing and return empty - we'll handle this differently
        return None, None, None

    return None, None, None

def convert_to_ox(item_key, properties):
    """Convert QB properties to OX format."""
    ox_item = {}

    # Basic mappings
    ox_item['label'] = properties.get('label', '')
    ox_item['weight'] = properties.get('weight', 0)
    ox_item['description'] = properties.get('description', '')

    # Stack: QB unique=true means stack=false in OX (unique items don't stack)
    unique = properties.get('unique', False)
    ox_item['stack'] = not unique

    # Close
    ox_item['close'] = properties.get('shouldClose', True)

    # Image: If present, put in client table
    image = properties.get('image')
    if image:
        ox_item['client'] = {'image': image}

    # Useable: Could add consume, but vary; maybe set to 0.5 for useable items
    useable = properties.get('useable', False)
    if useable:
        ox_item['consume'] = 0.5  # Arbitrary, can adjust

    return ox_item

def generate_ox_lua(items):
    """Generate OX Lua table string in proper OX format."""
    lines = ["return {"]
    for item_key, ox_item in items.items():
        props = []
        for k, v in ox_item.items():
            if k == 'client' and isinstance(v, dict):
                client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                props.append(f"{k} = {{{client_str}}}")
            elif isinstance(v, bool):
                props.append(f"{k} = {str(v).lower()}")
            elif isinstance(v, str):
                props.append(f"{k} = \"{v}\"")
            else:
                props.append(f"{k} = {v}")

        lines.append(f"    [\"{item_key}\"] = {{{', '.join(props)}}},")

    lines.append("}")
    return "\n".join(lines)

def parse_ox_item(content, start_idx):
    """Parse a multi-line OX item starting at start_idx."""
    lines = content[start_idx:]
    if not lines or not (lines[0].strip().startswith('["') or lines[0].strip().startswith("['")):
        return None, None, start_idx

    # Find the item key - support both double and single quotes
    match = re.match(r'\s*\[[\'"]([^\'"]+)[\'"]\]\s*=\s*\{\s*$', lines[0].strip())
    if not match:
        return None, None, start_idx
    item_key = match.group(1)

    # Find the closing }
    brace_count = 1
    end_idx = start_idx + 1
    properties = {}

    for i, line in enumerate(lines[1:], start_idx + 1):
        line = line.strip()
        if not line:
            continue

        if '{' in line:
            brace_count += line.count('{')
        if '}' in line:
            brace_count -= line.count('}')
            if brace_count == 0:
                end_idx = i
                break

        # Parse key = value lines (supports both bracketed ['key'] and unbracketed key formats)
        prop_match = re.match(r'\s*(?:\["([^"]+)"\]|\[\'([^\']+)\'\]|([a-zA-Z_][a-zA-Z0-9_]*))\s*=\s*(.+?),?\s*$', line)
        if prop_match:
            # Use bracketed key if present, otherwise unbracketed key
            key = prop_match.group(1) if prop_match.group(1) else (prop_match.group(2) if prop_match.group(2) else prop_match.group(3))
            value_str = prop_match.group(4).strip()

            if value_str.startswith('"') and value_str.endswith('"'):
                value = value_str[1:-1]
            elif value_str in ['true', 'false']:
                value = value_str == 'true'
            elif value_str.isdigit():
                value = int(value_str)
            elif '.' in value_str and value_str.replace('.', '').isdigit():
                value = float(value_str)
            elif value_str == 'nil':
                value = None
            elif value_str.startswith('{'):
                # Handle nested tables like server = { export = '...' }
                value = value_str
            else:
                value = value_str

            properties[key] = value

    return item_key, properties, end_idx

def parse_unquoted_qb_item(content, start_idx):
    """Parse a multi-line unquoted QB item starting at start_idx."""
    lines = content[start_idx:]
    if not lines:
        return None, None, start_idx

    # Find the item key - unquoted format like: napkin = {
    match = re.match(r'\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*\{\s*$', lines[0].strip())
    if not match:
        return None, None, start_idx
    item_key = match.group(1)

    # Find the closing }
    brace_count = 1
    end_idx = start_idx + 1
    properties = {}

    for i, line in enumerate(lines[1:], start_idx + 1):
        line = line.strip()
        if not line:
            continue

        if '{' in line:
            brace_count += line.count('{')
        if '}' in line:
            brace_count -= line.count('}')
            if brace_count == 0:
                end_idx = i
                break

        # Parse key = value lines
        prop_match = re.match(r'\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*([^,]+),?\s*$', line)
        if prop_match:
            key = prop_match.group(1)
            value_str = prop_match.group(2).strip()

            if value_str.startswith("'") and value_str.endswith("'"):
                value = value_str[1:-1]
            elif value_str.startswith('"') and value_str.endswith('"'):
                value = value_str[1:-1].replace('\\"', '"')
            elif value_str in ['true', 'false']:
                value = value_str == 'true'
            elif value_str.isdigit():
                value = int(value_str)
            elif '.' in value_str and value_str.replace('.', '').isdigit():
                value = float(value_str)
            elif value_str == 'nil':
                value = None
            else:
                value = value_str

            properties[key] = value

    return item_key, properties, end_idx

def parse_qb_item(content, start_idx):
    """Parse a multi-line QB item with double-quoted bracketed keys starting at start_idx."""
    lines = content[start_idx:]
    if not lines or not lines[0].strip().startswith('["'):
        return None, None, start_idx

    # Find the item key - QB format like: ["tv_small_monitor"] = {
    match = re.match(r'\s*\["([^"]+)"\]\s*=\s*\{\s*$', lines[0].strip())
    if not match:
        return None, None, start_idx
    item_key = match.group(1)

    # Find the closing }
    brace_count = 1
    end_idx = start_idx + 1
    properties = {}

    for i, line in enumerate(lines[1:], start_idx + 1):
        line = line.strip()
        if not line:
            continue

        if '{' in line:
            brace_count += line.count('{')
        if '}' in line:
            brace_count -= line.count('}')
            if brace_count == 0:
                end_idx = i
                break

        # Parse ["key"] = value lines
        prop_match = re.match(r'\s*\["([^"]+)"\]\s*=\s*(.+?),?\s*$', line)
        if prop_match:
            key = prop_match.group(1)
            value_str = prop_match.group(2).strip()

            if value_str.startswith('"') and value_str.endswith('"'):
                value = value_str[1:-1].replace('\\"', '"')
            elif value_str.startswith("'") and value_str.endswith("'"):
                value = value_str[1:-1]
            elif value_str in ['true', 'false']:
                value = value_str == 'true'
            elif value_str.isdigit():
                value = int(value_str)
            elif '.' in value_str and value_str.replace('.', '').isdigit():
                value = float(value_str)
            elif value_str == 'nil':
                value = None
            else:
                value = value_str

            properties[key] = value

    return item_key, properties, end_idx

def parse_qs_item(content, start_idx):
    """Parse a multi-line QS item with single-quoted bracketed keys starting at start_idx."""
    lines = content[start_idx:]
    if not lines or not lines[0].strip().startswith("['"):
        return None, None, start_idx

    # Find the item key - QS format like: ['tv_small_monitor'] = {
    match = re.match(r'\s*\[\'([^\']+)\'\]\s*=\s*\{\s*$', lines[0].strip())
    if not match:
        return None, None, start_idx
    item_key = match.group(1)

    # Find the closing }
    brace_count = 1
    end_idx = start_idx + 1
    properties = {}

    for i, line in enumerate(lines[1:], start_idx + 1):
        line = line.strip()
        if not line:
            continue

        if '{' in line:
            brace_count += line.count('{')
        if '}' in line:
            brace_count -= line.count('}')
            if brace_count == 0:
                end_idx = i
                break

        # Parse ['key'] = value lines
        prop_match = re.match(r'\s*\[\'([^\']+)\'\]\s*=\s*(.+?),?\s*$', line)
        if prop_match:
            key = prop_match.group(1)
            value_str = prop_match.group(2).strip()

            if value_str.startswith('"') and value_str.endswith('"'):
                value = value_str[1:-1].replace('\\"', '"')
            elif value_str.startswith("'") and value_str.endswith("'"):
                value = value_str[1:-1]
            elif value_str in ['true', 'false']:
                value = value_str == 'true'
            elif value_str.isdigit():
                value = int(value_str)
            elif '.' in value_str and value_str.replace('.', '').isdigit():
                value = float(value_str)
            elif value_str == 'nil':
                value = None
            else:
                value = value_str

            properties[key] = value

    return item_key, properties, end_idx

def main(input_folder, output_folder):
    """Main conversion function with error handling and statistics"""
    try:
        if not os.path.exists(input_folder):
            raise ConverterError(f"Input folder {input_folder} does not exist.")
        os.makedirs(output_folder, exist_ok=True)

        input_file = os.path.join(input_folder, 'items.txt')
        if not os.path.exists(input_file):
            raise ConverterError("items.txt not found in input folder.")

        with open(input_file, 'r', encoding='utf-8') as f:
            content = f.read()

        lines = content.split('\n')
        items = {}
        stats = ConversionStats()
        output_lines = []
        i = 0

        while i < len(lines):
            original_line = lines[i]
            line = original_line.strip()
            if not line:
                i += 1
                continue

            # Preserve comments
            if line.startswith('--'):
                output_lines.append(original_line)
                i += 1
                continue

            # Handle multi-line SQL INSERT statements
            if line.upper().startswith('INSERT INTO') and 'VALUES' in line.upper():
                # Collect all lines until we find the closing semicolon
                sql_lines = [line]
                j = i + 1
                while j < len(lines):
                    next_line = lines[j].strip()
                    sql_lines.append(next_line)
                    if next_line.endswith(';'):
                        break
                    j += 1

                # Join all SQL lines and parse
                full_sql = ' '.join(sql_lines)
                multi_sql_match = re.match(r"INSERT\s+INTO\s+`items`\s*\([^)]*\)\s*VALUES\s*(.+?)\s*;", full_sql, re.IGNORECASE)
                if multi_sql_match:
                    values_str = multi_sql_match.group(1)
                    # Split by ), ( to get individual value tuples
                    value_tuples = re.split(r'\)\s*,\s*\(', values_str)

                    for value_tuple in value_tuples:
                        # Clean up the tuple and extract values
                        value_tuple = value_tuple.strip('()')
                        # Match 3+ values: 'name', 'label', weight, ... (flexible column count)
                        tuple_match = re.match(r"\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*(\d+)", value_tuple)
                        if tuple_match:
                            item_key = tuple_match.group(1)
                            label = tuple_match.group(2)
                            weight = int(tuple_match.group(3))

                            if item_key in items:
                                logging.warning(f"Duplicate item '{item_key}' found, keeping first occurrence")
                                stats.duplicates += 1
                                stats.duplicate_items.append(f"SQL: {item_key} - {label}")
                                continue

                            properties = {
                                'name': item_key,
                                'label': label,
                                'weight': weight
                            }

                            ox_item = convert_to_ox(item_key, properties)
                            items[item_key] = ox_item
                            # Generate OX Lua line
                            props = []
                            for k, v in ox_item.items():
                                if k == 'client' and isinstance(v, dict):
                                    client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                                    props.append(f"{k} = {{{client_str}}}")
                                elif isinstance(v, bool):
                                    props.append(f"{k} = {str(v).lower()}")
                                elif isinstance(v, str):
                                    props.append(f"{k} = \"{v}\"")
                                else:
                                    props.append(f"{k} = {v}")
                            output_lines.append(f"    [\"{item_key}\"] = {{{', '.join(props)}}},")
                            stats.sql_items += 1
                            stats.total_items += 1

                i = j + 1  # Skip all lines we processed
                continue

            # Try single-line OX parsing first to preserve complex structures
            ox_match = re.match(r'\s*\[[\'"]([^\'"]+)[\'"]\]\s*=\s*\{(.+)\},?\s*$', line)
            if ox_match and not re.search(r'\["[^"]+"\]\s*=', ox_match.group(2)) and not re.search(r'\[\'[^\']+\'\]\s*=', ox_match.group(2)):
                # Single-line OX format, preserve as is
                item_key = ox_match.group(1)
                if item_key in items:
                    logging.warning(f"Duplicate item '{item_key}' found, keeping first occurrence")
                    stats.duplicates += 1
                    stats.duplicate_items.append(f"OX single-line: {item_key}")
                    i += 1
                    continue
                items[item_key] = True  # Mark as processed
                output_lines.append(f"    {line}")
                stats.ox_items += 1
                stats.total_items += 1
                i += 1
                continue

            # Try single-line QB/SQL parsing
            item_key, properties, format_type = parse_item_line(line)
            if item_key and properties:
                if item_key in items:
                    logging.warning(f"Duplicate item '{item_key}' found, keeping first occurrence")
                    stats.duplicates += 1
                    label = properties.get('label', 'Unknown')
                    format_name = format_type.replace('_', ' ').title() if format_type else 'Unknown'
                    stats.duplicate_items.append(f"{format_name}: {item_key} - {label}")
                    i += 1
                    continue

                ox_item = convert_to_ox(item_key, properties)
                items[item_key] = ox_item
                # Generate OX Lua line
                props = []
                for k, v in ox_item.items():
                    if k == 'client' and isinstance(v, dict):
                        client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                        props.append(f"{k} = {{{client_str}}}")
                    elif isinstance(v, bool):
                        props.append(f"{k} = {str(v).lower()}")
                    elif isinstance(v, str):
                        props.append(f"{k} = \"{v}\"")
                    else:
                        props.append(f"{k} = {v}")
                output_lines.append(f"    [\"{item_key}\"] = {{{', '.join(props)}}},")

                # Count by format type
                if format_type == 'sql':
                    stats.sql_items += 1
                elif format_type == 'qb_unquoted':
                    stats.qb_items += 1
                elif format_type == 'qb':
                    stats.qb_items += 1
                elif format_type == 'ox':
                    stats.ox_items += 1
                else:
                    stats.qb_items += 1  # Default to QB
                stats.total_items += 1
                i += 1
                continue

            # Try multi-line QB parsing (bracketed keys)
            qb_key, qb_properties, end_idx = parse_qb_item(lines, i)
            if qb_key and qb_properties:
                if qb_key in items:
                    logging.warning(f"Duplicate item '{qb_key}' found, keeping first occurrence")
                    stats.duplicates += 1
                    label = qb_properties.get('label', 'Unknown')
                    stats.duplicate_items.append(f"QB multi-line: {qb_key} - {label}")
                    i = end_idx + 1 if end_idx > i else i + 1
                    continue

                # Convert QB properties to standard format
                ox_item = convert_to_ox(qb_key, qb_properties)
                items[qb_key] = ox_item
                # Generate OX Lua line
                props = []
                for k, v in ox_item.items():
                    if k == 'client' and isinstance(v, dict):
                        client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                        props.append(f"{k} = {{{client_str}}}")
                    elif isinstance(v, bool):
                        props.append(f"{k} = {str(v).lower()}")
                    elif isinstance(v, str):
                        props.append(f"{k} = \"{v}\"")
                    else:
                        props.append(f"{k} = {v}")
                output_lines.append(f"    [\"{qb_key}\"] = {{{', '.join(props)}}},")
                stats.qb_items += 1
                stats.total_items += 1
                i = end_idx + 1
                continue

            # Try multi-line QS parsing (single quoted keys)
            qs_key, qs_properties, end_idx = parse_qs_item(lines, i)
            if qs_key and qs_properties:
                if qs_key in items:
                    logging.warning(f"Duplicate item '{qs_key}' found, keeping first occurrence")
                    stats.duplicates += 1
                    label = qs_properties.get('label', 'Unknown')
                    stats.duplicate_items.append(f"QS multi-line: {qs_key} - {label}")
                    i = end_idx + 1 if end_idx > i else i + 1
                    continue

                # Convert QS properties to standard format
                ox_item = convert_to_ox(qs_key, qs_properties)
                items[qs_key] = ox_item
                # Generate OX Lua line
                props = []
                for k, v in ox_item.items():
                    if k == 'client' and isinstance(v, dict):
                        client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                        props.append(f"{k} = {{{{client_str}}}}")
                    elif isinstance(v, bool):
                        props.append(f"{k} = {str(v).lower()}")
                    elif isinstance(v, str):
                        props.append(f"{k} = \"{v}\"")
                    else:
                        props.append(f"{k} = {v}")
                output_lines.append(f"    [\"{qs_key}\"] = {{{', '.join(props)}}},")
                stats.qs_items += 1
                stats.total_items += 1
                i = end_idx + 1
                continue

            # Try multi-line OX parsing - preserve as is
            if lines[i].strip().startswith('["') or lines[i].strip().startswith("['"):
                ox_key, ox_properties, end_idx = parse_ox_item(lines, i)
                if ox_key:
                    if ox_key in items:
                        logging.warning(f"Duplicate item '{ox_key}' found, keeping first occurrence")
                        stats.duplicates += 1
                        stats.duplicate_items.append(f"OX multi-line: {ox_key}")
                        i = end_idx + 1 if end_idx > i else i + 1
                        continue
                    # Preserve multi-line OX item as is
                    for j in range(i, end_idx + 1):
                        output_lines.append(lines[j])
                    items[ox_key] = True  # Mark as processed
                    stats.ox_items += 1
                    stats.total_items += 1
                    i = end_idx + 1
                    continue

            # Try multi-line unquoted QB parsing
            qb_key, qb_properties, end_idx = parse_unquoted_qb_item(lines, i)
            if qb_key and qb_properties:
                if qb_key in items:
                    logging.warning(f"Duplicate item '{qb_key}' found, keeping first occurrence")
                    stats.duplicates += 1
                    label = qb_properties.get('label', 'Unknown')
                    stats.duplicate_items.append(f"Unquoted QB multi-line: {qb_key} - {label}")
                    i = end_idx + 1 if end_idx > i else i + 1
                    continue

                # Convert QB properties to standard format
                ox_item = convert_to_ox(qb_key, qb_properties)
                items[qb_key] = ox_item
                # Generate OX Lua line
                props = []
                for k, v in ox_item.items():
                    if k == 'client' and isinstance(v, dict):
                        client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                        props.append(f"{k} = {{{client_str}}}")
                    elif isinstance(v, bool):
                        props.append(f"{k} = {str(v).lower()}")
                    elif isinstance(v, str):
                        props.append(f"{k} = \"{v}\"")
                    else:
                        props.append(f"{k} = {v}")
                output_lines.append(f"    [\"{qb_key}\"] = {{{', '.join(props)}}},")
                stats.qb_items += 1
                stats.total_items += 1
                i = end_idx + 1
                continue

            # Check for SQL format
            if line.upper().startswith('INSERT INTO'):
                # Try parsing as SQL
                sql_item_key, sql_properties = parse_item_line(line)
                if sql_item_key and sql_properties:
                    if sql_item_key in items:
                        logging.warning(f"Duplicate item '{sql_item_key}' found, keeping first occurrence")
                        stats.duplicates += 1
                        i += 1
                        continue

                    ox_item = convert_to_ox(sql_item_key, sql_properties)
                    items[sql_item_key] = ox_item
                    # Generate OX Lua line
                    props = []
                    for k, v in ox_item.items():
                        if k == 'client' and isinstance(v, dict):
                            client_str = ", ".join(f"{ck} = \"{cv}\"" for ck, cv in v.items())
                            props.append(f"{k} = {{{client_str}}}")
                        elif isinstance(v, bool):
                            props.append(f"{k} = {str(v).lower()}")
                        elif isinstance(v, str):
                            props.append(f"{k} = \"{v}\"")
                        else:
                            props.append(f"{k} = {v}")
                    output_lines.append(f"    [\"{sql_item_key}\"] = {{{', '.join(props)}}},")
                    stats.sql_items += 1
                    stats.total_items += 1
                    i += 1
                    continue

            logging.error(f"Failed to parse line {i+1}: {line[:80]}...")
            stats.failed_parses += 1
            stats.failed_lines.append(f"Line {i+1}: {line}")
            i += 1

        if output_lines or items:
            # Add return { at the beginning if not already
            if output_lines and not any('return {' in line for line in output_lines[:5]):
                output_lines.insert(0, 'return {')
            else:
                output_lines.insert(0, 'return {')
            output_lines.append('}')

            # Compact the output
            output_content = '\n'.join(output_lines)
            compacted_content = compact_lua_blocks(output_content)

            output_file = os.path.join(output_folder, 'items_converted.lua')
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(compacted_content)
            print(f"Converted items written to {output_file}")

            # Write duplicates to file
            if stats.duplicate_items:
                duplicates_file = os.path.join(input_folder, '..', 'duplicates', 'duplicates.txt')
                os.makedirs(os.path.dirname(duplicates_file), exist_ok=True)
                with open(duplicates_file, 'w', encoding='utf-8') as f:
                    f.write("Duplicate Items Found:\n")
                    f.write("=" * 50 + "\n")
                    for item in stats.duplicate_items:
                        f.write(f"{item}\n")
                print(f"Duplicate items written to {duplicates_file}")

            # Write failed lines to file
            if stats.failed_lines:
                failed_file = os.path.join(input_folder, '..', 'failed', 'failed.txt')
                os.makedirs(os.path.dirname(failed_file), exist_ok=True)
                with open(failed_file, 'w', encoding='utf-8') as f:
                    f.write("Failed to Parse Lines:\n")
                    f.write("=" * 50 + "\n")
                    for line in stats.failed_lines:
                        f.write(f"{line}\n")
                print(f"Failed lines written to {failed_file}")

            stats.print_stats()
        else:
            print("No items parsed.")

    except ConverterError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python converter.py <input_folder> <output_folder>")
        sys.exit(1)

    input_folder = sys.argv[1]
    output_folder = sys.argv[2]
    main(input_folder, output_folder)
