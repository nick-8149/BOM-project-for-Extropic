import io
import math
import os
import pandas as pd
from typing import List, Dict, Any, Tuple
from fastapi import HTTPException, status

from app.config import settings

REQUIRED_COLUMNS = ["part_number"]

COLUMN_MAPPINGS = {
    # Part Number variations
    "part number": "part_number",
    "mpn": "part_number",
    "mfg part number": "part_number",
    "mfg part #": "part_number",
    "component number": "part_number",
    "manufacturer part number": "part_number",
    "part no": "part_number",
    "part no.": "part_number",
    "p/n": "part_number",
    # Manufacturer variations
    "manufacturer": "manufacturer_name",
    "mfg": "manufacturer_name",
    "manufacturer name": "manufacturer_name",
    "mfg name": "manufacturer_name",
    "mfr": "manufacturer_name",
    # Serial Number (ignored but mapped to prevent confusion)
    "sl. no.": "serial_no",
    "sl no": "serial_no",
    "sl.no.": "serial_no",
    "s.no": "serial_no",
    "sr. no.": "serial_no",
    "#": "serial_no",
    "item": "serial_no",
    "line": "serial_no",
    # Quantity variations
    "qty": "quantity",
    "quantity": "quantity",
    "comp. qty (cun)": "quantity",
    # Description variations
    "description": "part_description",
    "part description": "part_description",
    "object description": "part_description",
    "desc": "part_description",
    # Supplier variations
    "supplier": "supplier_name",
    "supplier name": "supplier_name",
    "supplier name / supplier part number": "supplier_name"
}

def _clean_text_cell(val) -> str:
    """Safely convert a raw CSV/Excel cell to stripped string without .0 integer artifacts."""
    if pd.isna(val) or val is None:
        return ""
    if isinstance(val, float) and math.isfinite(val) and val.is_integer():
        return str(int(val))
    text = str(val).strip()
    if text.lower() in {"nan", "none"}:
        return ""
    return text


def parse_and_validate_bom(file_bytes: bytes, filename: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Parses BOM bytes into rows and performs structural validations:
    - Verifies file type extension
    - Matches column headers using flexible mappings
    - Checks for required columns
    - Detects empty values and duplicate rows
    """
    # 1. Validate Filename & Format
    safe_name = os.path.basename((filename or "").strip())
    if not safe_name or "\x00" in safe_name or ".." in (filename or "").replace("\\", "/").split("/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or unsafe BOM filename.",
        )
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded BOM file is empty.",
        )

    ext = safe_name.lower().split('.')[-1] if '.' in safe_name else ''
    is_csv = ext == 'csv'
    is_xlsx = ext in ('xlsx', 'xls')
    
    if ext == 'pdf':
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PDF files are not supported. Please convert to Excel (.xlsx) or CSV (.csv) first."
        )
    
    if not (is_csv or is_xlsx):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '.{ext}'. Only Excel (.xlsx, .xls) and CSV (.csv) are supported."
        )

    # 2. Load File into Pandas
    try:
        if is_csv:
            df = pd.read_csv(io.BytesIO(file_bytes), dtype=object)
        else:
            # For Excel, load first with no header using dtype=object to prevent float64 part-number corruption
            df_raw = pd.read_excel(io.BytesIO(file_bytes), header=None, dtype=object)
            
            # Find the first row that looks like it has part number or column headers
            part_keywords = ["part number", "part_number", "part_no", "part no", "mpn", "part#", "part #", "p/n", "component number", "component no"]
            header_row_index = 0
            
            for idx, row in df_raw.iterrows():
                row_vals = [str(val).strip().lower() for val in row.values if pd.notna(val)]
                # If any cell in this row matches our part number keywords, we treat it as header row
                if any(any(kw in val for kw in part_keywords) for val in row_vals):
                    header_row_index = idx
                    break
            
            # Re-read or slice from the found header row
            if header_row_index > 0:
                # Set the columns to the values in the header row
                headers = df_raw.iloc[header_row_index].tolist()
                # Clean headers to be strings, handle nan
                headers = [str(h).strip() if pd.notna(h) else f"Unnamed: {i}" for i, h in enumerate(headers)]
                
                df = df_raw.iloc[header_row_index + 1:].copy()
                df.columns = headers
                df = df.reset_index(drop=True)
            else:
                # Fallback to standard reading
                df = pd.read_excel(io.BytesIO(file_bytes), dtype=object)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to parse tabular data: {str(e)}"
        )

    # 3. Map Header Columns
    # Normalize headers
    raw_columns = df.columns.tolist()
    mapped_columns = {}
    
    # Define keywords/substrings to look for
    part_keywords = ["part number", "part_number", "part_no", "part no", "mpn", "part#", "part #", "p/n", "component number", "component no"]
    mfr_keywords = ["manufacturer", "mfg", "mfr", "make", "brand"]
    qty_keywords = ["qty", "quantity", "count", "q.ty"]
    desc_keywords = ["desc", "description", "part_description", "comment", "remarks"]
    supplier_keywords = ["supplier", "vendor", "distributor"]
    
    for original_col in raw_columns:
        col_lower = str(original_col).strip().lower()
        
        # Check for Part Number match
        if any(kw in col_lower for kw in part_keywords):
            mapped_columns[original_col] = "part_number"
        # Check for Manufacturer match
        elif any(kw in col_lower for kw in mfr_keywords):
            mapped_columns[original_col] = "manufacturer_name"
        # Check for Quantity match
        elif any(kw in col_lower for kw in qty_keywords):
            mapped_columns[original_col] = "quantity"
        # Check for Description match
        elif any(kw in col_lower for kw in desc_keywords):
            mapped_columns[original_col] = "part_description"
        # Check for Supplier match
        elif any(kw in col_lower for kw in supplier_keywords):
            mapped_columns[original_col] = "supplier_name"
            
    df = df.rename(columns=mapped_columns)

    # Ensure required columns exist after mapping
    missing_req = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_req:
        available = ', '.join(df.columns.tolist())
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing required columns: {', '.join(missing_req)}. Detected columns after mapping: [{available}]"
        )

    # manufacturer_name is optional - fill with empty string if missing
    if "manufacturer_name" not in df.columns:
        df["manufacturer_name"] = ""

    # 4. Fill defaults and sanitize
    max_rows = int(getattr(settings, "MAX_BOM_ROWS", 5000))
    if len(df) > max_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"BOM exceeds maximum allowed row limit of {max_rows} rows.",
        )

    has_quantity_column = "quantity" in df.columns
    if has_quantity_column:
        raw_qty = pd.to_numeric(df["quantity"], errors="coerce")
        if (raw_qty.dropna() < 0).any() or not all(math.isfinite(float(x)) for x in raw_qty.dropna()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="BOM contains invalid negative or non-finite component quantities.",
            )
        # Preserve missing/blank quantities as None rather than fabricating 1.0
        df["quantity"] = raw_qty.where(raw_qty.notna(), None)
    else:
        # Preserve absent quantity column as None rather than silently assuming 1.0
        df["quantity"] = None
        
    if "part_description" not in df.columns:
        df["part_description"] = ""
    if "supplier_name" not in df.columns:
        df["supplier_name"] = ""

    # Clean text values safely without turning NaN into literal "nan" or ints into ".0"
    df["part_number"] = df["part_number"].map(_clean_text_cell)
    df["manufacturer_name"] = df["manufacturer_name"].map(_clean_text_cell)
    df["part_description"] = df["part_description"].map(_clean_text_cell)
    df["supplier_name"] = df["supplier_name"].map(_clean_text_cell)

    total_rows = len(df)
    
    # 5. Detect missing values in critical columns and skip repeated header rows
    header_repeat_mask = (
        df["part_number"].str.lower().isin({"part number", "part_number", "part_no", "part no", "mpn", "p/n", "component number", "component no"})
        & df["manufacturer_name"].str.lower().isin({"", "manufacturer", "mfg", "mfr", "make", "brand"})
    )
    empty_pn_mask = df["part_number"].isin(["", "nan", "None"]) | header_repeat_mask
    missing_part_rows = df[empty_pn_mask].index.tolist()
    missing_mfr_rows = df[df["manufacturer_name"].isin(["", "nan", "None"])].index.tolist()
    
    # Drop rows missing Part Number or repeated headers, then re-index sequentially
    df = df[~empty_pn_mask].reset_index(drop=True)

    if len(df) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="BOM contains zero valid component rows with part numbers.",
        )

    # 6. Detect Duplicates
    dup_mask = df.duplicated(subset=["part_number", "manufacturer_name"], keep="first")
    duplicate_count = int(dup_mask.sum())
    missing_qty_count = int(df["quantity"].isna().sum())
    
    # Convert to records dict list
    records = []
    for idx, row in df.iterrows():
        raw_qty_val = row["quantity"]
        qty_val = None if pd.isna(raw_qty_val) else float(raw_qty_val)
        records.append({
            "serial_number": int(idx + 1),
            "original_part_number": row["part_number"],
            "original_manufacturer": row["manufacturer_name"],
            "original_supplier": row["supplier_name"],
            "original_description": row["part_description"],
            "quantity": qty_val,
        })
        
    validation_summary = {
        "total_rows": total_rows,
        "valid_rows": len(records),
        "missing_part_numbers": len(missing_part_rows),
        "missing_manufacturer_names": len(missing_mfr_rows),
        "duplicate_rows": duplicate_count,
        "has_quantity_column": has_quantity_column,
        "missing_quantities": missing_qty_count,
    }
    
    return records, validation_summary
