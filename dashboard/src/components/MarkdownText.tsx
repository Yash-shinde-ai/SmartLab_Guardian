import { Fragment } from 'react';
import { Link } from 'react-router-dom';

function renderInline(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRegex = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\([^)\s]+\))/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(<Fragment key={`t-${key++}`}>{text.slice(lastIndex, match.index)}</Fragment>);
    }
    const token = match[0];
    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code key={`c-${key++}`} className="copilot-inline-code">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(<strong key={`b-${key++}`}>{renderInline(token.slice(2, -2))}</strong>);
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(<em key={`i-${key++}`}>{renderInline(token.slice(1, -1))}</em>);
    } else if (token.startsWith('[')) {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch) {
        const [, label, href] = linkMatch;
        if (href.startsWith('/')) {
          nodes.push(
            <Link key={`l-${key++}`} to={href} className="copilot-md-link">
              {label}
            </Link>,
          );
        } else if (/^https?:\/\//i.test(href)) {
          nodes.push(
            <a
              key={`a-${key++}`}
              href={href}
              target="_blank"
              rel="noreferrer noopener"
              className="copilot-md-link"
            >
              {label}
            </a>,
          );
        } else {
          nodes.push(<Fragment key={`u-${key++}`}>{label}</Fragment>);
        }
      } else {
        nodes.push(<Fragment key={`f-${key++}`}>{token}</Fragment>);
      }
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(<Fragment key={`e-${key++}`}>{text.slice(lastIndex)}</Fragment>);
  }
  return nodes;
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(trimmed);
}

function parseTableCells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim());
}

export default function MarkdownText({ content }: { content: string }) {
  const normalized = content.replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre key={`code-${blockKey++}`} className="copilot-code-block" data-language={lang || undefined}>
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    // Horizontal rule
    if (/^(?:---|\*\*\*|___)\s*$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${blockKey++}`} className="copilot-md-hr" />);
      i += 1;
      continue;
    }

    // Heading (# .. ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2];
      const className = `copilot-md-h copilot-md-h${level}`;
      if (level === 1) blocks.push(<h2 key={`h-${blockKey++}`} className={className}>{renderInline(text)}</h2>);
      else if (level === 2) blocks.push(<h3 key={`h-${blockKey++}`} className={className}>{renderInline(text)}</h3>);
      else blocks.push(<h4 key={`h-${blockKey++}`} className={className}>{renderInline(text)}</h4>);
      i += 1;
      continue;
    }

    // Table block
    if (trimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = parseTableCells(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim() !== '') {
        rows.push(parseTableCells(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${blockKey++}`} className="copilot-table-wrap">
          <table className="copilot-md-table">
            <thead>
              <tr>
                {headers.map((h, idx) => (
                  <th key={idx}>{renderInline(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx}>{renderInline(row[cIdx] ?? '')}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push(
        <blockquote key={`bq-${blockKey++}`} className="copilot-md-quote">
          {quoteLines.map((qLine, qIdx) => (
            <p key={qIdx}>{renderInline(qLine)}</p>
          ))}
        </blockquote>,
      );
      continue;
    }

    // Unordered list (supports 2+ space nested bullets rendered as clean sub-items)
    if (/^\s*[-*]\s+/.test(line)) {
      const items: { nested: boolean; text: string }[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const rawItem = lines[i];
        const indent = rawItem.length - rawItem.trimStart().length;
        items.push({
          nested: indent >= 2,
          text: rawItem.trim().replace(/^[-*]\s+/, ''),
        });
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${blockKey++}`} className="copilot-md-list">
          {items.map((item, idx) => (
            <li key={idx} className={item.nested ? 'nested' : undefined}>
              {renderInline(item.text)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${blockKey++}`} className="copilot-md-list ordered">
          {items.map((text, idx) => (
            <li key={idx}>{renderInline(text)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (collect adjacent non-structural lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const nextLine = lines[i];
      const nextTrimmed = nextLine.trim();
      if (
        !nextTrimmed ||
        nextTrimmed.startsWith('```') ||
        /^(#{1,4})\s+/.test(nextTrimmed) ||
        /^(?:---|\*\*\*|___)\s*$/.test(nextTrimmed) ||
        nextTrimmed.startsWith('>') ||
        /^\s*[-*]\s+/.test(nextLine) ||
        /^\s*\d+\.\s+/.test(nextLine) ||
        (nextTrimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(nextTrimmed);
      i += 1;
    }
    blocks.push(
      <p key={`p-${blockKey++}`} className="copilot-md-p">
        {renderInline(paraLines.join(' '))}
      </p>,
    );
  }

  return <div className="copilot-markdown">{blocks}</div>;
}
