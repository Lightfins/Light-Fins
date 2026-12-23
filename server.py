
import http.server
import socketserver
import json
import os
import re
import sys

# Ensure we can import from the execution directory
sys.path.append(os.getcwd())

try:
    from execution.pricing_engine import calculate_total_premium
except ImportError as e:
    print(f"Error importing application logic: {e}")
    calculate_total_premium = None

PORT = 8084
MAX_WIDER_FAMILY = 8  # Rows on the form

def calculate_principal_premium(data):
    """
    Monthly premium for the principal, or "" when it cannot be calculated.
    Family members are only submitted as counts, and pricing them needs their
    ages, so applications with family are left blank instead of estimated.
    """
    cover = re.sub(r'\D', '', str(data.get('cover', '')))  # "R20,000" or "R20 000"
    has_family = any(int(count) for count in (data.get('family') or {}).values())
    if has_family or not cover or not data.get('age') or not calculate_total_premium:
        return ""
    premium_info = calculate_total_premium(
        [{'category': 'principal', 'age': int(data['age']), 'cover_amount': int(cover)}],
        plan=data.get('plan') or 'value'
    )
    return str(int(premium_info['total']))  # No cents: the form has 5 spaces


def build_application(data):
    """
    Map the prototype's answers { name, age, id, cover, plan, family } to the
    schema required by mapping.json. Anything the applicant was not asked stays
    empty, to be completed by hand on the printed form.
    """
    first_name, _, surname = data.get('name', '').strip().partition(' ')
    bank = data.get('bank_details') or {}

    # The prototype sends counts {aunt: 2, gogo: 1}, not names or ID numbers
    extended_lives = [
        {"relationship": relation.capitalize()}
        for relation, count in (data.get('family') or {}).items()
        if relation not in ('spouse', 'child')  # Their rows have no relationship box
        for _ in range(int(count))
    ]
    if len(extended_lives) > MAX_WIDER_FAMILY:
        raise ValueError(f"The form has room for {MAX_WIDER_FAMILY} wider family members, but {len(extended_lives)} were submitted")

    return {
        "policyholder": {
            "first_names": first_name,
            "surname": surname,
            "id_number": data.get('id', ''),
            "cellphone": data.get('phone', '').replace(' ', ''),  # Remove spaces for PDF limit
            "email": data.get('email', '')
        },
        "payment": {
            "monthly_premium": calculate_principal_premium(data),
            "bank_name": bank.get('bank', ''),
            "account_number": bank.get('accountNumber', ''),
            "branch_code": bank.get('branchCode', '')
        },
        "lives_covered": {
            "extended": extended_lives
        }
    }


class SanlamHandler(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/api/submit-application':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            try:
                data = json.loads(post_data)
                
                app_data = build_application(data)

                # Save to JSON for the script
                json_path = os.path.join(os.getcwd(), '.tmp', f"data_{data.get('id', '')}.json")
                pdf_out_path = os.path.join(os.getcwd(), 'Sanlam_application_filled.pdf') # Overwrite unique for demo
                
                # Ensure .tmp exists
                os.makedirs(os.path.join(os.getcwd(), '.tmp'), exist_ok=True)
                
                with open(json_path, 'w') as f:
                    json.dump(app_data, f)

                # Run the Filler Script
                import subprocess
                
                # python execution/fill_sanlam_pdf.py "Sanlam application.pdf" data.json execution/mapping.json output.pdf
                cmd = [
                    sys.executable,
                    os.path.join(os.getcwd(), 'execution', 'fill_sanlam_pdf.py'),
                    os.path.join(os.getcwd(), 'Sanlam application.pdf'),
                    json_path,
                    os.path.join(os.getcwd(), 'execution', 'mapping.json'),
                    pdf_out_path
                ]
                
                print(f"Running PDF Filler: {' '.join(cmd)}")
                result = subprocess.run(cmd, capture_output=True, text=True)
                
                if result.returncode == 0:
                     response_data = {
                        "status": "success",
                        "message": "Application generated successfully",
                        "path": pdf_out_path,
                        "logs": result.stdout
                    }
                else:
                    print(f"PDF Filler Error: {result.stderr}")
                    response_data = {
                        "status": "error",
                        "message": f"PDF Generation Failed: {result.stderr}"
                    }

                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response_data).encode('utf-8'))
                
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
        else:
            self.send_error(404, "File not found")

if __name__ == "__main__":
    print(f"Sanlam Server running at http://localhost:{PORT}")
    print("Press Ctrl+C to stop")

    with socketserver.TCPServer(("", PORT), SanlamHandler) as httpd:
        httpd.serve_forever()
