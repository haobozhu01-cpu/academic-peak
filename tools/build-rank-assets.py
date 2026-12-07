"""Build the two browser assets used by GitHub Pages from the editable sources."""
import argparse
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ESBUILD_VERSION = '0.25.12'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--esbuild', help='Path to a local esbuild executable')
    args = parser.parse_args()
    destination = args.destination
    destination.mkdir(parents=True, exist_ok=True)
    command = [args.esbuild] if args.esbuild else ['npx', '--yes', 'esbuild@'+ESBUILD_VERSION]

    def build(name, inputs):
        source = b'\n;\n'.join((ROOT / path).read_bytes() for path in inputs)
        compiled = subprocess.run(
            [*command, '--minify', '--format=iife', '--charset=utf8', '--log-level=error'],
            input=source, stdout=subprocess.PIPE, check=True,
        ).stdout
        digest = hashlib.sha256(compiled).hexdigest()[:16]
        filename = f'{name}.{digest}.js'
        (destination / filename).write_bytes(compiled)
        print(f'{filename}: {len(source):,} → {len(compiled):,} bytes')
        return filename

    worker = build('rank-worker', ['rating-model.js', 'rank-worker.js'])
    ui = build('rank', ['rank.js'])
    template = (ROOT / 'index.html').read_text(encoding='utf-8')
    entry = '<script defer src="./rank.js"></script>'
    if template.count(entry) != 1:
        raise ValueError('Could not identify the ranking script in index.html')
    script = f'<script defer src="./{ui}" data-worker="./{worker}"></script>'
    (destination / 'index.html').write_text(template.replace(entry, script), encoding='utf-8')


if __name__ == '__main__':
    main()
