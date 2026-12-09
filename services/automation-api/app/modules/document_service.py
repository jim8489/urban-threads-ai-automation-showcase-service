"""Safe PDF invoice extraction and deterministic validation helpers."""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class InvoiceLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=180)
    quantity: int = Field(ge=1, le=1_000_000)
    unit_price: Decimal = Field(ge=0)
    line_total: Decimal = Field(ge=0)


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_number: str = Field(min_length=2, max_length=80)
    supplier_name: str = Field(min_length=2, max_length=160)
    purchase_order_number: str = Field(min_length=2, max_length=80)
    currency: str = Field(min_length=3, max_length=3)
    subtotal: Decimal = Field(ge=0)
    tax: Decimal = Field(ge=0)
    total: Decimal = Field(ge=0)
    invoice_date: str | None = Field(default=None, max_length=32)
    line_items: list[InvoiceLineItem] = Field(default_factory=list, max_length=100)

    @classmethod
    def from_text(cls, content: str) -> InvoiceFields:
        def capture(patterns: list[str], label: str) -> str:
            for pattern in patterns:
                match = re.search(pattern, content, flags=re.IGNORECASE | re.MULTILINE)
                if match:
                    return match.group(1).strip().rstrip(".,;")
            raise ValueError(f"Could not reliably extract {label} from the PDF text")

        invoice_number = capture(
            [r"(?:invoice\s*(?:number|no\.?|#))\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]{1,79})"],
            "invoice number",
        )
        supplier = capture(
            [r"(?:supplier|vendor|seller)\s*[:#-]\s*([^\r\n]{2,160})"], "supplier name"
        )
        po_number = capture(
            [
                r"(?:purchase\s*order|PO)\s*(?:number|no\.?|#)?\s*[:#-]\s*([A-Z0-9][A-Z0-9/_-]{1,79})"
            ],
            "purchase-order number",
        )
        currency = capture(
            [r"(?:currency)\s*[:#-]\s*([A-Z]{3})", r"\b(BDT|USD|EUR|GBP)\b"], "currency"
        ).upper()

        def amount(label_patterns: list[str], label: str) -> Decimal:
            raw = capture(label_patterns, label).replace(",", "").strip()
            raw = re.sub(r"^[A-Z]{3}\s*", "", raw, flags=re.IGNORECASE)
            try:
                return Decimal(raw)
            except InvalidOperation as exc:
                raise ValueError(f"Could not parse {label}") from exc

        subtotal = amount(
            [r"(?:sub\s*total|subtotal)\s*[:=]?\s*(?:[A-Z]{3}\s*)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)"],
            "subtotal",
        )
        tax = amount(
            [r"(?:VAT|tax)\s*[:=]?\s*(?:[A-Z]{3}\s*)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)"], "tax"
        )
        total = amount(
            [
                r"\b(?:grand\s*total|invoice\s*total|total\s*due|total)\s*[:=]?\s*(?:[A-Z]{3}\s*)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
            ],
            "total",
        )
        date_match = re.search(
            r"(?:invoice\s*date|date)\s*[:#-]\s*([^\r\n]{4,32})", content, flags=re.IGNORECASE
        )
        line_items: list[InvoiceLineItem] = []
        item_pattern = re.compile(
            r"^ITEM\s*:\s*([^|]{1,64})\s*\|\s*([^|]{1,180})\s*\|\s*(\d{1,7})\s*\|"
            r"\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*\|\s*"
            r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*$",
            re.IGNORECASE | re.MULTILINE,
        )
        for match in item_pattern.finditer(content):
            quantity = int(match.group(3))
            unit_price = Decimal(match.group(4).replace(",", ""))
            line_total = Decimal(match.group(5).replace(",", ""))
            if unit_price * quantity != line_total:
                raise ValueError("Invoice line arithmetic does not balance")
            line_items.append(
                InvoiceLineItem(
                    sku=match.group(1).strip(),
                    description=match.group(2).strip(),
                    quantity=quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                )
            )
        return cls(
            invoice_number=invoice_number,
            supplier_name=supplier,
            purchase_order_number=po_number,
            currency=currency,
            subtotal=subtotal,
            tax=tax,
            total=total,
            invoice_date=date_match.group(1).strip() if date_match else None,
            line_items=line_items,
        )


def extract_pdf_text(
    raw: bytes, *, max_pages: int = 25, max_chars: int = 500_000
) -> tuple[str, int, bool]:
    """Extract digital PDF text; optionally OCR scanned pages when local Tesseract is available.

    Returns (text, page_count, used_ocr). Original bytes remain stored separately in the tenant DB.
    """
    if not raw.startswith(b"%PDF-"):
        raise ValueError("The uploaded file does not have a valid PDF signature")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf_dependency_missing") from exc
    try:
        reader = PdfReader(BytesIO(raw), strict=True)
        page_total = len(reader.pages)
    except Exception as exc:
        raise ValueError("PDF structure is invalid or unreadable") from exc
    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are not accepted")
    if not 1 <= page_total <= max_pages:
        raise ValueError(f"PDF page count must be between 1 and {max_pages}")
    pages: list[str] = []
    try:
        for page in reader.pages:
            value = page.extract_text() or ""
            pages.append(value[:max_chars])
    except Exception as exc:
        raise ValueError("PDF text layer could not be read") from exc
    result = "\n\n".join(pages).strip()
    used_ocr = False
    if len(result) < 30:
        try:
            import io

            import fitz  # type: ignore[import-not-found]
            import pytesseract  # type: ignore[import-not-found]
            from PIL import Image  # type: ignore[import-not-found]

            doc = fitz.open(stream=raw, filetype="pdf")
            ocr_pages: list[str] = []
            for page in doc:
                pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                image = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_pages.append(pytesseract.image_to_string(image, timeout=15)[:max_chars])
            result = "\n\n".join(ocr_pages).strip()
            used_ocr = bool(result)
            doc.close()
        except Exception:
            # A scanned document remains available for manual review; no model-generated guesses.
            result = result or ""
    if len(result) > max_chars:
        result = result[:max_chars]
    return result, page_total, used_ocr


def document_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def validate_invoice_fields(
    fields: InvoiceFields, *, supplier: dict[str, Any] | None, purchase_order: dict[str, Any] | None
) -> list[str]:
    issues: list[str] = []
    if abs((fields.subtotal + fields.tax) - fields.total) > Decimal("0.01"):
        issues.append("Invoice arithmetic does not balance: subtotal plus tax differs from total")
    if supplier is None:
        issues.append("Supplier was not matched to the connected ERP supplier register")
    if purchase_order is None:
        issues.append("Purchase order was not matched to the connected ERP purchase-order register")
    else:
        if not fields.line_items:
            issues.append("Invoice has no explicit structured ITEM rows; manual review is required")
        po_supplier = str(purchase_order.get("supplier_name", "")).strip().casefold()
        if fields.supplier_name.strip().casefold() != po_supplier:
            issues.append("Invoice supplier does not match the purchase-order supplier")
        if str(purchase_order.get("currency", "")).upper() != fields.currency:
            issues.append("Invoice currency does not match the purchase-order currency")
        try:
            if Decimal(str(purchase_order.get("total_amount", "0"))) < fields.total:
                issues.append("Invoice total exceeds the purchase-order total")
        except (InvalidOperation, ValueError):
            issues.append("Purchase-order total could not be validated")
        po_lines = {
            str(item.get("sku", "")).casefold(): item
            for item in purchase_order.get("line_items", [])
            if isinstance(item, dict)
        }
        line_sum = Decimal("0.00")
        for invoice_line in fields.line_items:
            po_line = po_lines.get(invoice_line.sku.casefold())
            if po_line is None:
                issues.append(
                    f"Invoice SKU {invoice_line.sku} does not exist on the purchase order"
                )
                continue
            try:
                received = int(po_line.get("quantity_received", 0))
                unit_cost = Decimal(str(po_line.get("unit_cost", "0")))
            except (ValueError, TypeError, InvalidOperation):
                issues.append(f"Purchase-order line for {invoice_line.sku} is invalid")
                continue
            if invoice_line.quantity > received:
                issues.append(f"Invoice quantity exceeds received quantity for {invoice_line.sku}")
            if invoice_line.unit_price != unit_cost:
                issues.append(
                    f"Invoice unit cost does not match purchase order for {invoice_line.sku}"
                )
            line_sum += invoice_line.line_total
        if fields.line_items and abs(line_sum - fields.subtotal) > Decimal("0.01"):
            issues.append("Invoice line totals do not equal the invoice subtotal")
    return issues
