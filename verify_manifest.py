import json, hashlib, os

m = json.load(open(r'C:\Users\paolo\Downloads\StutterPulse_code\PARTS_MANIFEST.json'))
fh = m['file_hashes']
files = m['files']

checked = 0
mismatches = 0
for f in files:
    path = os.path.join(r'C:\Users\paolo\Downloads\StutterPulse_code', f)
    if os.path.exists(path):
        actual = hashlib.sha256(open(path,'rb').read()).hexdigest()
        expected = fh.get(f, '')
        if actual.lower() != expected.lower():
            mismatches += 1
            print('MISMATCH:', f)
        checked += 1

print(f'PARTS_MANIFEST.json: {checked}/({len(files)}) file hash verifiche, {mismatches} mismatch')
print('PROJECT_MEMORY.md in files:', 'PROJECT_MEMORY.md' in files)
print('Total files:', len(files))
