#!/usr/bin/env python3
"""Publish scheduled blog posts.

Reads .github/scheduled-posts.json. For each entry that is due and not yet on main:
  - copies blog/<slug>.html from the entry's branch
  - copies the post's card into each listing page that the branch lists it on
  - adds the sitemap entry
  - makes one commit per post (the workflow pushes)

Safe to run repeatedly: a post already on main is skipped.
Env: FORCE_NOW=<ISO time> treats that as "now" (used for the dry run).
Prints 'PUBLISHED=<slug,slug>' at the end and writes it to $GITHUB_OUTPUT.
"""
import json, os, re, subprocess, sys, datetime as dt, pathlib
import xml.dom.minidom

ROOT = pathlib.Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())
LISTINGS = ['blog/index.html', 'blog-google-ads.html', 'blog-seo.html', 'blog-websites.html']
GRID_STARTS = ['<div class="blog-grid" id="blogGrid">', '<div class="blog-grid">']


def git(*a, check=True):
    return subprocess.run(['git', *a], cwd=ROOT, text=True, capture_output=True, check=check)


def now():
    f = os.environ.get('FORCE_NOW')
    if f:
        return dt.datetime.fromisoformat(f.replace('Z', '+00:00'))
    return dt.datetime.now(dt.timezone.utc)


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))


def show(ref, path):
    r = git('show', f'{ref}:{path}', check=False)
    return r.stdout if r.returncode == 0 else None


def publish(entry):
    slug, branch = entry['slug'], entry['branch']
    ref = f'origin/{branch}'
    r = git('fetch', '--no-tags', 'origin', f'{branch}:refs/remotes/{ref}', check=False)
    if r.returncode != 0:
        print(f'  !! cannot fetch {branch}: {r.stderr.strip()}')
        return False
    post = show(ref, f'blog/{slug}.html')
    if not post:
        print(f'  !! blog/{slug}.html not found on {branch}')
        return False

    (ROOT / f'blog/{slug}.html').write_text(post)

    card_re = re.compile(r'<a href="/blog/' + re.escape(slug) + r'" class="post-card"[^>]*>.*?</a>', re.S)
    listed = 0
    for page in LISTINGS:
        src = show(ref, page)
        if not src:
            continue
        m = card_re.search(src)
        if not m:
            continue
        p = ROOT / page
        cur = p.read_text()
        if f'href="/blog/{slug}"' in cur:
            continue
        start = next((g for g in GRID_STARTS if g in cur), None)
        if not start:
            print(f'  !! no blog grid in {page}')
            return False
        # find the end of the grid opening line and insert the card straight after it
        idx = cur.index(start) + len(start)
        cur = cur[:idx] + '\n\n        ' + m.group(0) + cur[idx:]
        p.write_text(cur)
        listed += 1
    if listed == 0:
        print('  !! post was not listed on any page')
        return False

    # sitemap
    smap_branch = show(ref, 'sitemap.xml') or ''
    m = re.search(r'<url>\s*<loc>https://www\.jwcperformance\.co\.uk/blog/' + re.escape(slug) + r'</loc>\s*<lastmod>([^<]+)</lastmod>\s*</url>', smap_branch)
    lastmod = m.group(1) if m else now().strftime('%Y-%m-%d')
    sp = ROOT / 'sitemap.xml'
    s = sp.read_text()
    if f'/blog/{slug}<' not in s:
        blog_re = re.compile(r'(<loc>https://www\.jwcperformance\.co\.uk/blog/</loc>\s*<lastmod>)([^<]+)(</lastmod>\s*</url>)')
        bm = blog_re.search(s)
        if not bm:
            print('  !! blog/ entry missing from sitemap')
            return False
        newlast = max(bm.group(2), lastmod)
        entry_xml = f'\n  <url>\n    <loc>https://www.jwcperformance.co.uk/blog/{slug}</loc>\n    <lastmod>{lastmod}</lastmod>\n  </url>'
        s = s[:bm.start()] + bm.group(1) + newlast + bm.group(3) + entry_xml + s[bm.end():]
        sp.write_text(s)
    xml.dom.minidom.parse(str(sp))  # must stay valid XML

    git('add', f'blog/{slug}.html', 'sitemap.xml', *LISTINGS)
    git('-c', 'user.name=JWC scheduled publisher', '-c', 'user.email=actions@users.noreply.github.com',
        'commit', '-m', f'Publish scheduled blog post: {slug}')
    return True


def main():
    entries = json.loads((ROOT / '.github/scheduled-posts.json').read_text())
    entries.sort(key=lambda e: e['publish_at'])
    t = now()
    done = []
    failed = []
    for e in entries:
        slug = e['slug']
        if (ROOT / f'blog/{slug}.html').exists():
            print(f'{slug}: already on main, skipping')
            continue
        if parse_time(e['publish_at']) > t:
            print(f'{slug}: not due until {e["publish_at"]}')
            continue
        print(f'{slug}: due, publishing')
        if publish(e):
            done.append(slug)
        else:
            failed.append(slug)
            git('reset', '--hard', 'HEAD', check=False)
            git('clean', '-fd', 'blog', check=False)
    out = 'PUBLISHED=' + ','.join(done)
    print(out)
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(out + '\n')
    if failed:
        print('FAILED: ' + ', '.join(failed))
        sys.exit(1)


main()
