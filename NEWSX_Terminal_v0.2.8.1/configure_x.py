"""Store locally using Windows DPAPI, or export environment variables instead."""
import getpass, json, os, sys, subprocess, base64
from pathlib import Path
if os.name!='nt':sys.exit('Windows DPAPI helper only. Use X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET environment variables on other systems.')
keys=('X_API_KEY','X_API_SECRET','X_ACCESS_TOKEN','X_ACCESS_SECRET')
values={k:getpass.getpass(k+': ').strip() for k in keys}
if not all(values.values()):sys.exit('All four values required; nothing saved.')
# stdin avoids putting secrets in process command lines.
script="$plain=[Console]::In.ReadToEnd(); $bytes=[Text.Encoding]::UTF8.GetBytes($plain); Add-Type -AssemblyName System.Security; [Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($bytes,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser))"
r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],input=json.dumps(values),text=True,capture_output=True,check=True)
p=Path(os.environ.get('NEWSX_DATA',Path(__file__).resolve().parent/'data'));p.mkdir(parents=True,exist_ok=True);(p/'credentials.dpapi').write_text(r.stdout.strip(),encoding='ascii');print('Encrypted credentials saved for your Windows user. No API request sent.')
