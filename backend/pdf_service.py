import os
import re
import json
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from io import BytesIO

class FormDataError(ValueError):
    """The submitted data cannot be written to the form as given."""


class PDFService:
    def __init__(self, template_path, mapping_path):
        self.template_path = template_path
        self.mapping_path = mapping_path
        self.mapping = self._load_mapping()

    def _load_mapping(self):
        if os.path.exists(self.mapping_path):
            with open(self.mapping_path, 'r') as f:
                return json.load(f)
        return {}

    def generate_overlay(self, data):
        packet = BytesIO()
        # Create a new PDF with Reportlab
        can = canvas.Canvas(packet, pagesize=A4)
        
        # Iterating through all mapped fields
        # structure of mapping.json: { "field_key": { "page": 0, "x": 100, "y": 200, "type": "text" } }
        for key, field in self.mapping.items():
            page_num = field.get('page', 0)
            x = field.get('x', 0)
            y = field.get('y', 0)
            field_type = field.get('type', 'text')
            
            # Resolve data value using dotted notation if necessary
            val = self._get_value(data, key)
            if not val:
                continue

            # Switch to correct page in overlay if needed
            # (Note: simpler to create one overlay page per template page and merge)
            # For now, we'll assume the mapping includes page index and we draw only if active page
            
        can.save()
        packet.seek(0)
        return packet

    def _get_value(self, data, path):
        keys = path.split('.')
        rv = data
        for key in keys:
            if isinstance(rv, dict):
                rv = rv.get(key)
            elif isinstance(rv, list) and key.isdigit():
                rv = rv[int(key)] if int(key) < len(rv) else None
            else:
                return None
        return rv

    def _format(self, value, fmt):
        value = str(value).strip()
        if fmt == "date":  # 1990-01-31 -> 19900131, one digit per box
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise FormDataError(f"'{value}' is not a valid date (expected YYYY-MM-DD)")
            return value.replace("-", "")
        if fmt == "digits":
            return re.sub(r"\s", "", value)
        if fmt == "phone":  # +27 82 555 1234 -> 0825551234
            return re.sub(r"^\+?27(?=\d{9}$)", "0", re.sub(r"[\s()-]", "", value))
        return value

    def _check_row_counts(self, data):
        """Refuse lists that are longer than the rows on the form, so nobody is left off."""
        rows = {}
        for key in self.mapping:
            match = re.match(r"(.+?)\.(\d+)\.", key)
            if match:
                rows[match[1]] = max(rows.get(match[1], 0), int(match[2]) + 1)
        for path, limit in rows.items():
            count = len(self._get_value(data, path) or [])
            if count > limit:
                raise FormDataError(f"{path}: the form has room for {limit}, but {count} were submitted")

    def _form_values(self, data, max_lengths):
        """Resolve the mapping into {field name: text} and {radio group: option}."""
        self._check_row_counts(data)
        spouse_removed = not self._get_value(data, "livesCovered.spouse.enabled")
        texts, choices = {}, {}
        for key, field in self.mapping.items():
            if key.startswith("livesCovered.spouse.") and spouse_removed:
                continue
            value = self._get_value(data, key)
            if value is None or str(value).strip() == "":
                continue
            name = field["pypdf_name"]
            if "choices" in field:
                if value not in field["choices"]:
                    raise FormDataError(f"{key}: '{value}' is not an option on the form")
                choices[name] = field["choices"][value]
                continue
            text = self._format(value, field.get("format"))
            limit = max_lengths.get(name)
            if limit and len(text) > limit:
                raise FormDataError(f"{key}: '{text}' is too long, the form has {limit} spaces")
            texts[name] = text
        return texts, choices

    def fill_pdf(self, data, output_path):
        # clone_from keeps the AcroForm; appending pages one by one drops it
        output = PdfWriter(clone_from=self.template_path)
        widgets = [
            annot.get_object()
            for page in output.pages
            for annot in page.get("/Annots", [])
            if annot.get_object().get("/Subtype") == "/Widget"
        ]
        owner = lambda widget: widget if "/T" in widget else widget["/Parent"].get_object()
        max_lengths = {owner(w)["/T"]: owner(w)["/MaxLen"] for w in widgets if "/MaxLen" in owner(w)}

        texts, choices = self._form_values(data, max_lengths)

        for page in output.pages:
            if "/Annots" in page:
                output.update_page_form_field_values(page, texts, auto_regenerate=False)
        for widget in widgets:
            group = owner(widget)
            option = choices.get(group["/T"])
            if option:
                group[NameObject("/V")] = NameObject(option)
                selected = option in widget["/AP"]["/N"]
                widget[NameObject("/AS")] = NameObject(option if selected else "/Off")

        with open(output_path, "wb") as outputStream:
            output.write(outputStream)

    def generate_debug_pdf(self, output_path):
        """Generates a PDF showing coordinates for alignment."""
        existing_pdf = PdfReader(open(self.template_path, "rb"))
        output = PdfWriter()

        for i in range(len(existing_pdf.pages)):
            page = existing_pdf.pages[i]
            packet = BytesIO()
            can = canvas.Canvas(packet, pagesize=A4)
            can.setFont("Helvetica", 8)
            can.setStrokeColorRGB(1, 0, 0) # Red
            
            # Draw a grid
            for x in range(0, 600, 50):
                can.line(x, 0, x, 842)
                can.drawString(x, 10, str(x))
            for y in range(0, 850, 50):
                can.line(0, y, 595, y)
                can.drawString(10, y, str(y))
                
            can.save()
            packet.seek(0)
            overlay_pdf = PdfReader(packet)
            page.merge_page(overlay_pdf.pages[0])
            output.add_page(page)

        with open(output_path, "wb") as outputStream:
            output.write(outputStream)
