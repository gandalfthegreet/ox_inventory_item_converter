# Item Converter

A robust Python tool for converting inventory items between QB-Core, OX Inventory, and SQL formats to OX Inventory format.

## Overview

This converter handles multiple input formats and converts them to the standardized OX Inventory item format. It includes comprehensive error handling, duplicate detection, and conversion statistics.

## Supported Input Formats

### 1. QB-Core Format
```lua
["item_name"] = {["name"] = "item_name", ["label"] = "Item Label", ["weight"] = 100, ["type"] = "item", ["image"] = "item.png", ["unique"] = false, ["useable"] = true, ["shouldClose"] = true, ["combinable"] = nil, ["description"] = "Item description"},
```

### 2. QS-Inventory Format
```lua
['item_name'] = {
    ['name'] = 'item_name',
    ['label'] = 'Item Label',
    ['weight'] = 100,
    ['type'] = 'item',
    ['image'] = 'item.png',
    ['unique'] = false,
    ['useable'] = true,
    ['shouldClose'] = true,
    ['combinable'] = nil,
    ['description'] = 'Item description'
},
```

### 3. OX Inventory Format
```lua
["item_name"] = {
    label = "Item Label",
    weight = 100,
    stack = true,
    close = true,
    description = "Item description"
},
```

### 4. SQL INSERT Format
```sql
INSERT INTO `items` (`name`, `label`, `weight`, `rare`, `can_remove`) VALUES ('item_name', 'Item Label', 100, 0, 1);
```

## Usage


### Example
```bash
cd python\item_converter; python converter.py input output
```

### Files
- **Input**: `input/items.txt` - Place your items in any of the supported formats
- **Output**: `output/items_converted.lua` - Converted OX format items

## Features

### Multi-Format Support
- Automatically detects and parses QB-Core, OX, and SQL formats
- Handles single-line QB items and multi-line OX items
- Processes SQL INSERT statements

### Property Conversion
- **QB-Core** → **OX Format**:
  - `unique = true` → `stack = false`
  - `shouldClose` → `close`
  - `image` → `client.image`
  - `useable` → `consume = 0.5` (if applicable)
  - Maintains all other properties

### Error Handling
- Custom exceptions for better error messages
- Comprehensive input validation
- Graceful handling of malformed input
- Logging of conversion issues

### Duplicate Detection
- Identifies duplicate item keys
- Logs warnings for duplicates
- Keeps first occurrence, skips subsequent duplicates

### Conversion Statistics
After conversion, displays:
```
Conversion Statistics:
  Total items: 21
  QB format: 7
  QS format: 7
  OX format: 7
  SQL format: 0
  Failed parses: 0
  Duplicates removed: 0
```

## Output Format

The converter produces clean OX Inventory format:

```lua
return {
    ['item_name'] = {label = 'Item Label', weight = 100, description = 'Item description', stack = true, close = true, client = {image = 'item.png'}},
    ['unique_item'] = {label = 'Unique Item', weight = 500, description = 'Rare item', stack = false, close = true},
}
```

## Configuration

The converter includes sensible defaults but can be extended with configuration for:
- Custom property mappings
- Default values for missing properties
- Output formatting options

## Requirements

- Python 3.6+
- No external dependencies (uses only standard library)

## Troubleshooting

### Common Issues

1. **"items.txt not found"**
   - Ensure `input/items.txt` exists and contains valid item data

2. **"Failed to parse line X"**
   - Check the item format on line X
   - Ensure proper Lua syntax (balanced quotes, brackets, etc.)

3. **No items converted**
   - Verify input file contains valid item definitions
   - Check for syntax errors in the input

### Debug Mode
Add logging to see detailed conversion information:
```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

## Examples

### Input File (items.txt)
```
["water"] = {["name"] = "water", ["label"] = "Water", ["weight"] = 200, ["type"] = "item", ["image"] = "water.png", ["unique"] = false, ["useable"] = true, ["shouldClose"] = true, ["combinable"] = nil, ["description"] = "Refreshing water"},
["bread"] = {["name"] = "bread", ["label"] = "Bread", ["weight"] = 150, ["type"] = "item", ["image"] = "bread.png", ["unique"] = false, ["useable"] = true, ["shouldClose"] = true, ["combinable"] = nil, ["description"] = "Fresh bread"},

["burger"] = {
    label = "Burger",
    weight = 250,
    stack = true,
    close = true,
    description = "Delicious burger"
},

INSERT INTO `items` (`name`, `label`, `weight`, `rare`, `can_remove`) VALUES ('cola', 'Cola', 200, 0, 1);
```

### Output File (items_converted.lua)
```lua
return {
    ['water'] = {label = 'Water', weight = 200, description = 'Refreshing water', stack = true, close = true, client = {image = 'water.png'}, consume = 0.5},
    ['bread'] = {label = 'Bread', weight = 150, description = 'Fresh bread', stack = true, close = true, client = {image = 'bread.png'}, consume = 0.5},
    ['burger'] = {label = 'Burger', weight = 250, description = 'Delicious burger', stack = true, close = true},
    ['cola'] = {label = 'Cola', weight = 200, description = '', stack = true, close = true},
}
```

## Contributing

The converter is designed to be extensible. To add support for new formats:
1. Add a new parsing function in `parse_item_line()`
2. Update the conversion logic in `convert_to_ox()`
3. Test with sample data

## License

The code is licensed under the GNU GPL v3 (see `LICENSE`).

`input/items.txt` is a copy of the example `data/items.lua` from [ox_inventory](https://github.com/overextended/ox_inventory) by Overextended (GPL-3.0), kept as sample input.
