import json, hashlib, os

# Load manifest
m = json.load(open(r'C:\Users\paolo\Downloads\StutterPulse_code\PARTS_MANIFEST.json'))
fh = m['file_hashes']

# Get actual hash of .gitignore
path = r'C:\Users\paolo\Downloads\StutterPulse_code\.gitignore'
actual = hashlib.sha256(open(path, 'rb').read()).hexdigest()
fh['.gitignore'] = actual.lower()

# Save
with open(r'C:\Users\paolo\Downloads\StutterPulse_code\PARTS_MANIFEST.json', 'w') as f:
    json.dump(m, f, indent=2)

# Verify
fh2 = json.load(open(r'C:\Users\paolo\Downloads\StutterPulse_code\PARTS_MANIFEST.json'))['file_hashes']
path2 = r'C:\Users\paolo\Downloads\StutterPulse_code\.gitignore'
actual2 = hashlib.sha256(open(path2, 'rb').read()).hexdigest()
match = fh2.get('.gitignore', '') == actual2.lower()
print('.gitignore hash updated:', match)
print('Hash stored:', fh2.get('.gitignore'))

# Now check all mismatches
files = m['files']
checked = 0
mismatches = 0
for f in files:
    fp = os.path.join(r'C:\Users\paolo\Downloads\StutterPulse_code', f)
    if os.path.exists(fp):
        a = hashlib.sha256(open(fp, 'rb').read()).hexdigest()
        e = fh2.get(f, '')
        if a.lower() != e.lower():
            mismatches += 1
            print('MISMATCH:', f)
        checked += 1
print(f'Checked: {checked}/({len(files)}), Mismatches: {mismatches}')
