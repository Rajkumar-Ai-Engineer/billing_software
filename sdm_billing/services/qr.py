import io
import base64
import barcode
from barcode.writer import ImageWriter


def generate_barcode_base64(code_text: str) -> str:
    """
    Generates a base64 encoded PNG image for Code128 barcode.
    """
    if not code_text:
        return ""
    try:
        clean_text = str(code_text).strip()
        code128 = barcode.get_barcode_class("code128")
        writer = ImageWriter()
        buffer = io.BytesIO()
        barcode_instance = code128(clean_text, writer=writer)
        barcode_instance.write(
            buffer,
            options={
                "write_text": True,
                "text_distance": 2.0,
                "quiet_zone": 2.0,
                "module_height": 8.0,
                "module_width": 0.2
            }
        )
        return base64.b64encode(buffer.getvalue()).decode("utf-8")
    except Exception as e:
        print(f"Barcode generation error: {e}")
        return ""
