#!/usr/bin/env python3
import os
import argparse
import markdown
import re
import json
import time
from datetime import datetime
from jinja2 import Environment, FileSystemLoader, select_autoescape


def extract_headings(body):
    """Extract all headings from markdown body, excluding code blocks."""
    headings = []
    in_code_block = False
    
    for line in body.split('\n'):
        stripped = line.strip()
        
        # Track code block boundaries
        if stripped.startswith('```') or stripped.startswith('~~~'):
            in_code_block = not in_code_block
            continue
        
        # Skip lines inside code blocks
        if in_code_block:
            continue
        
        # Extract headings (h1-h6)
        if stripped.startswith('#'):
            level = 0
            for char in stripped:
                if char == '#':
                    level += 1
                else:
                    break
            if level > 0 and level <= 6 and stripped[level:level+1] == ' ':
                text = stripped[level:].strip()
                slug = re.sub(r'[^\w\s-]', '', text.lower())
                slug = re.sub(r' +', '-', slug)
                headings.append({'level': level, 'text': text, 'slug': slug})
    return headings


def generate_toc_html(headings, levels_to_include):
    """Generate HTML for table of contents.
    
    Args:
        headings: List of heading dictionaries
        levels_to_include: List of heading levels to include (e.g., [1, 2])
    """
    if not headings:
        return ''
    
    # Filter headings based on requested levels
    filtered = [h for h in headings if h['level'] in levels_to_include]
    if not filtered:
        return ''
    
    html = '<div class="table-of-contents">\n<h2>Contents</h2>\n<ul>\n'
    for heading in filtered:
        # Determine CSS class based on level (h2+ get indented)
        css_class = f'toc-h{heading["level"]}' if heading['level'] > 1 else ''
        class_attr = f' class="{css_class}"' if css_class else ''
        html += f'<li{class_attr}><a href="#{heading["slug"]}">{heading["text"]}</a></li>\n'
    html += '</ul>\n</div>\n'
    return html


def extract_frontmatter(content):
    """Extract YAML-style frontmatter from markdown content."""
    if not content.startswith('---'):
        return {}, content
    
    match = re.match(r'^---\n(.*?)\n---\n(.*)$', content, re.DOTALL)
    if not match:
        return {}, content
    
    fm_text, body = match.groups()
    fm = {}
    for line in fm_text.split('\n'):
        if ':' in line:
            key, val = line.split(':', 1)
            fm[key.strip()] = val.strip().strip('"\'')
    return fm, body


def extract_title(path):
    """Extract title from frontmatter or first markdown heading."""
    with open(path, "r", encoding="utf-8") as fh:
        content = fh.read()
    
    fm, body = extract_frontmatter(content)
    if 'title' in fm:
        return fm['title']
    
    for line in body.split('\n'):
        line = line.strip()
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return None


def extract_text_content(path):
    """Extract plain text content from markdown file."""
    with open(path, 'r', encoding='utf-8') as fh:
        content = fh.read()
    fm, body = extract_frontmatter(content)
    # Convert markdown to HTML then strip tags for plain text
    html = markdown.markdown(body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'])
    # Simple HTML tag removal
    text = re.sub(r'<[^>]+>', '', html)
    # Clean up whitespace
    text = ' '.join(text.split())
    return text


def find_pages(src):
    pages = []
    for root, dirs, files in os.walk(src):
        for f in sorted(files):
            if f.lower().endswith('.md') and f.lower() != 'index.md':
                path = os.path.join(root, f)
                rel = os.path.relpath(path, src)
                # Normalize section directory to lowercase and replace spaces with hyphens
                parts = rel.split(os.sep)
                parts[0] = parts[0].lower().replace(' ', '-')
                # Normalize subsection names if they exist
                for i in range(1, len(parts)):
                    parts[i] = parts[i].lower().replace(' ', '-')
                normalized_rel = os.sep.join(parts)
                # Skip asset/static folders
                exclude_dirs = {'assets', 'static'}
                if any(p.lower() in exclude_dirs for p in parts):
                    continue
                url = os.path.splitext(normalized_rel)[0] + '.html'
                title = extract_title(path) or os.path.splitext(f)[0].replace('-', ' ').replace('_', ' ').title()
                section = rel.split(os.sep)[0] if os.sep in rel else ''
                subsection = rel.split(os.sep)[1] if len(rel.split(os.sep)) > 2 else None
                text = extract_text_content(path)
                # Get modification time
                mtime = os.path.getmtime(path)
                pages.append({'path': path, 'rel': normalized_rel, 'url': url.replace(os.sep, '/'), 'title': title, 'section': section, 'subsection': subsection, 'text': text, 'mtime': mtime})
    return pages


def build_search_index(pages):
    """Build a searchable index from all pages."""
    documents = []
    for i, page in enumerate(pages):
        doc = {
            'id': str(i),
            'title': page['title'],
            'url': '/' + page['url'],
            'content': page['text'][:500],  # Limit content preview
            'type': 'page'
        }
        documents.append(doc)
    return documents


def extract_recent_facts(facts_md_path, limit=10):
    """Extract up to `limit` most recent facts from facts.md between FACTS:START and FACTS:END."""
    if not os.path.isfile(facts_md_path):
        return []
    with open(facts_md_path, 'r', encoding='utf-8') as fh:
        content = fh.read()
    _, body = extract_frontmatter(content)
    match = re.search(r'<!--\s*FACTS:START\s*-->(.*?)<!--\s*FACTS:END\s*-->', body, re.DOTALL)
    if not match:
        return []
    facts_section = match.group(1).strip()
    if not facts_section:
        return []

    raw_blocks = [b.strip() for b in re.split(r'\n\s*\n', facts_section) if b.strip()]
    facts = []
    for block in raw_blocks:
        lines = [line.strip() for line in block.split('\n') if line.strip()]
        if lines and all(re.match(r'^[-*+]\s+', line) for line in lines):
            for line in lines:
                facts.append(re.sub(r'^[-*+]\s+', '', line))
        else:
            facts.append(block)
    return facts[:limit]


def build(src='content', out='site', templates_dir='templates'):
    env = Environment(loader=FileSystemLoader(templates_dir), autoescape=select_autoescape(['html', 'xml']))
    page_tpl = env.get_template('page.html')

    pages = find_pages(src)

    nav = {}
    for p in pages:
        sec = p['section'] or ''
        nav.setdefault(sec, []).append(p)

    # Exclude asset/static sections from nav
    exclude_dirs = {'assets', 'static'}
    sections = sorted([s for s in nav.keys() if s and s.lower() not in exclude_dirs])
    
    # Parse section names and shortcuts
    section_info = {}
    for section in sections:
        # Extract display name by removing trailing -K format if present
        display_name = section.rsplit('-', 1)[0] if '-' in section and len(section.rsplit('-', 1)[1]) == 1 else section
        # Use first letter of display name as shortcut (in lowercase)
        shortcut = display_name[0].lower() if display_name else ''
        section_info[section] = {'display': display_name, 'shortcut': shortcut}

    # Build top-level navigation items (sections plus standalone menu pages like facts)
    nav_items = [
        {
            'display': section_info[section]['display'],
            'shortcut': section_info[section]['shortcut'],
            'url': f"/{section.lower().replace(' ', '-')}/",
        }
        for section in sections
    ]

    facts_md_path = os.path.join(src, 'facts.md')
    if os.path.isfile(facts_md_path):
        nav_items.append({
            'display': 'facts',
            'shortcut': 'f',
            'url': '/facts.html',
        })
        nav_items.sort(key=lambda item: item['display'].lower())

    # render pages
    for p in pages:
        with open(p['path'], 'r', encoding='utf-8') as fh:
            content = fh.read()
        fm, body = extract_frontmatter(content)
        
        # Generate table of contents if requested
        toc_html = ''
        contents_list = fm.get('contents-list', '')
        if contents_list:
            # Parse the levels to include (e.g., "h1" or "h1,h2" or "h1,h2,h3")
            levels_to_include = []
            for level_str in contents_list.lower().replace(' ', '').split(','):
                if level_str.startswith('h') and level_str[1:].isdigit():
                    level = int(level_str[1:])
                    if 1 <= level <= 6:
                        levels_to_include.append(level)
            
            if levels_to_include:
                headings = extract_headings(body)
                toc_html = generate_toc_html(headings, levels_to_include)
        
        # Use toc extension with custom permalink
        html = markdown.markdown(body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'], 
                                extension_configs={'toc': {'permalink': False}})
        
        # Add title as h1 at the top if it's from frontmatter
        if 'title' in fm:
            html = f'<h1><a class="link" href="#" data-clipboard="{p["path"].replace("..", "code ~/mjnurse")}">{fm["title"]}</a></h1>\n' + html
        
        # Insert TOC after title if requested
        if toc_html:
            html = html.split('\n', 1)
            if len(html) > 1:
                html = html[0] + '\n' + toc_html + html[1]
            else:
                html = html[0] + '\n' + toc_html
        
        out_path = os.path.join(out, p['url'])
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        # Format last updated date
        last_updated = datetime.fromtimestamp(p['mtime']).strftime('%B %d, %Y')
        page_data = {**p, 'last_updated': last_updated}
        rendered = page_tpl.render(title=p['title'], content=html, nav_items=nav_items, sections=sections, section_info=section_info, page=page_data)
        with open(out_path, 'w', encoding='utf-8') as fh:
            fh.write(rendered)

    # Group pages by subsection
    def group_by_subsection(pages_list):
        subsections = {}
        direct_pages = []
        for p in pages_list:
            if p.get('subsection'):
                subsections.setdefault(p['subsection'], []).append(p)
            else:
                direct_pages.append(p)
        return direct_pages, subsections

    # per-section index pages
    for section in sections:
        pages_in_sec = nav[section]
        
        # Normalize section directory name: lowercase and replace spaces with hyphens
        section_url = section.lower().replace(' ', '-')
        
        # Check for index.md in the section directory
        index_md_path = os.path.join(src, section, 'index.md')
        section_intro = ''
        if os.path.isfile(index_md_path):
            with open(index_md_path, 'r', encoding='utf-8') as fh:
                content = fh.read()
            fm, body = extract_frontmatter(content)
            section_intro = markdown.markdown(body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'])
        
        direct_pages, subsections = group_by_subsection(pages_in_sec)
        
        # Separate script_ pages from regular pages
        regular_pages = []
        script_pages = []
        for p in direct_pages:
            # Check if the filename (not the title) starts with "script-"
            filename = os.path.basename(p['path']).lower()
            if filename.startswith('script-'):
                script_pages.append(p)
            else:
                regular_pages.append(p)
        
        # Build section index content with section title
        section_display = section_info[section]['display']
        index_content = f'<h1>{section_display.replace("_", " ")}</h1>\n' + section_intro

        # Combine subsections and regular pages in a single numbered list
        all_items = []
        
        # Add subsections first
        for subsec_name in sorted(subsections.keys()):
            subsec_url = subsec_name.lower().replace(' ', '-')
            all_items.append({
                'type': 'subsection',
                'name': subsec_name,
                'url': f'/{section_url}/{subsec_url}/',
                'title': subsec_name
            })
        
        # Sort regular pages - reverse alphabetical for blog section, normal for others
        if section.lower().replace(' ', '-') == 'blog':
            sorted_pages = sorted(regular_pages, key=lambda p: p['title'], reverse=True)
        else:
            sorted_pages = regular_pages

        # Add regular pages
        for p in sorted_pages:
            all_items.append({
                'type': 'page',
                'url': f'/{p["url"]}',
                'title': p['title'],
                'mtime': p['mtime']
            })
        
        # Render as numbered list with subsection indicators
        if all_items:
            index_content += '\n<ul class="page-list">\n'
            for i, item in enumerate(all_items, 1):
                icon_html = '&nbsp;&nbsp;<span class="subsection-icon">📁</span>' if item['type'] == 'subsection' else ''
                # Add date for regular pages
                date_html = ''
                if item['type'] == 'page' and 'mtime' in item:
                    date_str = datetime.fromtimestamp(item['mtime']).strftime('%d/%m/%y')
                    date_html = f' <span class="page-date">{date_str}</span>'
                index_content += f'  <li><a href="{item["url"]}" data-number="{i}"><span class="page-number">{i}</span>{item["title"].replace("_", " ")}{date_html}{icon_html}</a></li>\n'
            index_content += '</ul>\n'
        
        # Add Scripts section if there are script pages
        if script_pages:
            index_content += '\n<h2>Scripts</h2>\n<ul class="page-list">\n'
            # Continue numbering from where regular items left off
            start_num = len(all_items) + 1
            for i, p in enumerate(script_pages, start_num):
                date_str = datetime.fromtimestamp(p['mtime']).strftime('%d/%m/%y')
                date_html = f' <span class="page-date">{date_str}</span>'
                title = re.sub(r'^([^ ]+)', r'<b>\1</b>', p["title"])
                index_content += f'  <li><a href="/{p["url"]}" data-number="{i}"><span class="page-number">{i}</span><span>{title}{date_html}</span></a></li>\n'
            index_content += '</ul>\n'
        
        index_path = os.path.join(out, section_url, 'index.html')
        os.makedirs(os.path.dirname(index_path), exist_ok=True)
        # Get most recent mtime from all pages in this section (including subsections)
        section_max_mtime = max(p['mtime'] for p in pages_in_sec) if pages_in_sec else time.time()
        section_last_updated = datetime.fromtimestamp(section_max_mtime).strftime('%B %d, %Y')
        rendered = page_tpl.render(
            title=section, content=index_content, nav_items=nav_items, sections=sections, section_info=section_info, 
            page={'url': f'{section_url}/index.html', 'last_updated': section_last_updated})
        with open(index_path, 'w', encoding='utf-8') as fh:
            fh.write(rendered)
        
        # per-subsection index pages
        for subsec_name, subsec_pages in subsections.items():
            subsec_url = subsec_name.lower().replace(' ', '-')
            
            # Check for index.md in the subsection directory
            subsec_index_path = os.path.join(src, section, subsec_name, 'index.md')
            subsec_intro = ''
            if os.path.isfile(subsec_index_path):
                with open(subsec_index_path, 'r', encoding='utf-8') as fh:
                    content = fh.read()
                fm, body = extract_frontmatter(content)
                subsec_intro = markdown.markdown(body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'])
            
            # Separate script_ pages from regular pages in subsection
            subsec_regular = []
            subsec_scripts = []
            for p in subsec_pages:
                filename = os.path.basename(p['path']).lower()
                if filename.startswith('script_'):
                    subsec_scripts.append(p)
                else:
                    subsec_regular.append(p)
            
            subsec_content = f'<h1>{subsec_name.replace("_", " ")}</h1>\n' + subsec_intro + '\n<ul class="page-list">\n'
            for i, p in enumerate(subsec_regular, 1):
                date_str = datetime.fromtimestamp(p['mtime']).strftime('%d/%m/%y')
                date_html = f' <span class="page-date">{date_str}</span>'
                subsec_content += f'  <li><a href="/{p["url"]}" data-number="{i}"><span class="page-number">{i}</span>{p["title"]}{date_html}</a></li>\n'
            subsec_content += '</ul>\n'
            
            # Add Scripts section if there are script pages in subsection
            if subsec_scripts:
                subsec_content += '\n<h2>Scripts</h2>\n<ul class="page-list">\n'
                # Continue numbering from where regular pages left off
                start_num = len(subsec_regular) + 1
                for i, p in enumerate(subsec_scripts, start_num):
                    date_str = datetime.fromtimestamp(p['mtime']).strftime('%d/%m/%y')
                    date_html = f' <span class="page-date">{date_str}</span>'
                    subsec_content += f'  <li><a href="/{p["url"]}" data-number="{i}"><span class="page-number">{i}</span>{p["title"]}{date_html}</a></li>\n'
                subsec_content += '</ul>\n'
            
            subsec_out_path = os.path.join(out, section_url, subsec_url, 'index.html')
            os.makedirs(os.path.dirname(subsec_out_path), exist_ok=True)
            # Get most recent mtime from all pages in this subsection
            subsec_max_mtime = max(p['mtime'] for p in subsec_pages) if subsec_pages else time.time()
            subsec_last_updated = datetime.fromtimestamp(subsec_max_mtime).strftime('%B %d, %Y')
            rendered = page_tpl.render(
                title=subsec_name, content=subsec_content, nav_items=nav_items, sections=sections, section_info=section_info, 
                page={'url': f'{section_url}/{subsec_url}/index.html', 'last_updated': subsec_last_updated})
            with open(subsec_out_path, 'w', encoding='utf-8') as fh:
                fh.write(rendered)

    # root index listing top 20 most recently edited pages
    # Check for root index.md
    root_intro = ''
    root_index_path = os.path.join(src, 'index.md')
    if os.path.isfile(root_index_path):
        with open(root_index_path, 'r', encoding='utf-8') as fh:
            content = fh.read()
        fm, body = extract_frontmatter(content)
        root_intro = markdown.markdown(body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'])
    
    # Load tiles from tile*.md files in content root
    tiles = []
    import glob
    for tile_path in sorted(glob.glob(os.path.join(src, 'tile*.md'))):
        with open(tile_path, 'r', encoding='utf-8') as fh:
            tile_content = fh.read()
        tile_fm, tile_body = extract_frontmatter(tile_content)
        tile_html = markdown.markdown(tile_body, extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html'])
        tiles.append({
            'title': tile_fm.get('title', ''),
            'link': tile_fm.get('link', '#'),
            'content': tile_html,
            'icon': tile_fm.get('icon', '📄')
        })
    
    # Build tiles HTML
    tiles_html = ''
    if tiles:
        tiles_html = '<div class="tiles-container">\n'
        for tile in tiles:
            tiles_html += f'''  <div class="tile">
    <a href="{tile['link']}.html">
      <h3 class="tile-title">{tile['title']}</h3>
      <div class="tile-content">{tile['content']}</div>
    </a>
  </div>
'''
        tiles_html += '</div>\n\n'
    
    # Load up to 10 most recent facts from facts.md
    recent_facts = extract_recent_facts(facts_md_path, limit=10)
    facts_html = ''
    if recent_facts:
        facts_html = '\n<h2>Recent Facts</h2>\n<ul class="page-list">\n'
        for fact in recent_facts:
            date_html = ''
            fact_text = fact
            date_match = re.search(r'(?:\s*-\s*|\s+)\*(\d{4}-\d{2}-\d{2})\*\s*$', fact_text)
            if date_match:
                try:
                    date_str = datetime.strptime(date_match.group(1), '%Y-%m-%d').strftime('%d/%m/%y')
                    date_html = f' <span class="page-date">{date_str}</span>'
                    fact_text = fact_text[:date_match.start()].rstrip()
                except ValueError:
                    pass
            fact_rendered = markdown.markdown(
                fact_text,
                extensions=['fenced_code', 'codehilite', 'tables', 'toc', 'attr_list', 'md_in_html']
            ).strip()
            single_p = re.fullmatch(r'<p>(.*)</p>', fact_rendered, re.DOTALL)
            if single_p and '<p>' not in single_p.group(1):
                fact_rendered = single_p.group(1)
            # Avoid nested <a> tags inside the outer link to /facts.html
            fact_rendered = re.sub(r'</?a\b[^>]*>', '', fact_rendered)
            facts_html += f'  <li><a href="/facts.html"><span class="page-number">&bull;</span><span>{fact_rendered}{date_html}</span></a></li>\n'
        facts_html += '</ul>\n'

    # Sort pages by modification time (newest first), excluding asset/static pages
    recent_pages = [p for p in pages  \
                    if p.get('section') and p.get('section').lower() not in {'assets', 'static'} \
                    and p.get('url') not in {'notes/miscellaneous_notes.html', 'other/shortcut_keys.html', 'linuxbash/linux_bash_default_pack.html'}]
    recent_pages = sorted(recent_pages, key=lambda p: p['mtime'], reverse=True)[:20]
    
    index_content = root_intro + tiles_html + facts_html + '\n<h2>Recently Updated</h2>\n<ul class="page-list">\n'
    for i, p in enumerate(recent_pages, 1):
        date_str = datetime.fromtimestamp(p['mtime']).strftime('%d/%m/%y')
        date_html = f' <span class="page-date">{date_str}</span>'
        index_content += f'  <li><a href="/{p["url"]}" data-number="{i}"><span class="page-number">{i}</span>{p["title"]}{date_html}</a></li>\n'
    index_content += '</ul>\n'
    
    # Pass flag to indicate if we should hide the hero section
    # Get most recent mtime from all pages for the root index
    root_max_mtime = max(p['mtime'] for p in pages) if pages else time.time()
    root_last_updated = datetime.fromtimestamp(root_max_mtime).strftime('%B %d, %Y')
    page_data = {'url': 'index.html', 'hide_hero': bool(root_intro), 
                 'last_updated': root_last_updated}
    index_html = page_tpl.render(title='Home', content=index_content, nav_items=nav_items, sections=sections, section_info=section_info, page=page_data)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8') as fh:
        fh.write(index_html)

    # Create .nojekyll file for GitHub Pages
    with open(os.path.join(out, '.nojekyll'), 'w') as fh:
        fh.write('')

    # copy static
    static_src = os.path.normpath(os.path.join(src, 'static'))
    if os.path.isdir(static_src):
        import shutil
        dst = os.path.join(out, 'static')
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(static_src, dst)
        print(f'Copied static: {static_src} -> {dst}')
    else:
        print(f'Warning: Static directory not found at {static_src}')

    # copy favicon
    import shutil
    # Read MjN.png from static directory
    favicon_src = os.path.join(static_src, 'MjN.png')
    if os.path.isfile(favicon_src):
        favicon_dst = os.path.join(out, 'favicon.png')
        shutil.copy2(favicon_src, favicon_dst)
        print(f'Copied favicon: {favicon_src} -> {favicon_dst}')
    else:
        print(f'Warning: Favicon not found at {favicon_src}')

    # Copy assets and images from content directory to their respective locations
    import shutil
    for root, dirs, files in os.walk(src):
        # Look for assets or images directories
        for folder_name in ['assets', 'images']:
            if folder_name in dirs:
                folder_src = os.path.join(root, folder_name)
                # Calculate relative path from src
                rel_path = os.path.relpath(root, src)
                # Normalize the path (lowercase, replace spaces with hyphens)
                if rel_path != '.':
                    parts = rel_path.split(os.sep)
                    normalized_parts = [p.lower().replace(' ', '-') for p in parts]
                    rel_path_normalized = os.sep.join(normalized_parts)
                else:
                    rel_path_normalized = ''
                
                # Create destination path maintaining folder structure
                if rel_path_normalized:
                    folder_dst = os.path.join(out, rel_path_normalized, folder_name)
                else:
                    folder_dst = os.path.join(out, folder_name)
                
                # Copy the directory, ignoring permission errors
                try:
                    if os.path.exists(folder_dst):
                        shutil.rmtree(folder_dst)
                    shutil.copytree(folder_src, folder_dst, ignore_dangling_symlinks=True)
                    print(f'Copied {folder_name}: {folder_src} -> {folder_dst}')
                except (PermissionError, OSError) as e:
                    print(f'Warning: Could not copy some files from {folder_src}: {e}')
                    # Try to copy individual files that are accessible
                    os.makedirs(folder_dst, exist_ok=True)
                    for item in os.listdir(folder_src):
                        src_item = os.path.join(folder_src, item)
                        dst_item = os.path.join(folder_dst, item)
                        try:
                            if os.path.isfile(src_item):
                                shutil.copy2(src_item, dst_item)
                        except (PermissionError, OSError):
                            pass

    # Build and save search index
    search_index = build_search_index(pages)
    search_index_path = os.path.join(out, 'static', 'search-index.json')
    os.makedirs(os.path.dirname(search_index_path), exist_ok=True)
    with open(search_index_path, 'w', encoding='utf-8') as fh:
        json.dump(search_index, fh, indent=2)

    print('Site built to', out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Build a simple static site from Markdown')
    parser.add_argument('--src', '-s', default=os.path.join(os.path.expanduser('~'), 'mjnurse', 'mjnurse-website'), help='Source content directory')
    parser.add_argument('--out', '-o', default=os.path.join(os.path.expanduser('~'), 'mjnurse', 'mjnurse.github.io'), help='Output directory')
    parser.add_argument('--templates', '-t', default='templates', help='Templates directory')
    args = parser.parse_args()
    print(args)
    
    # Clean output directory contents before building (preserve directory and .git)
    import shutil
    if os.path.isdir(args.out):
        for item in os.listdir(args.out):
            item_path = os.path.join(args.out, item)
            # Skip .git directory to preserve git repo
            if item == '.git':
                continue
            try:
                if os.path.isfile(item_path) or os.path.islink(item_path):
                    os.unlink(item_path)
                elif os.path.isdir(item_path):
                    shutil.rmtree(item_path)
            except Exception as e:
                print(f'Warning: Could not delete {item_path}: {e}')
    
    print(f'Building site: {args.src} -> {args.out}')
    build(args.src, args.out, args.templates)
