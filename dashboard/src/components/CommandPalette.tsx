import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Building2, CornerDownLeft, Monitor, Search, Sparkles } from 'lucide-react';
import { allPages } from '../layouts/DashboardLayout';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import { hasOperationalAccess } from '../utils/roles';

type Entry = { id: string; group: string; label: string; hint?: string; icon: typeof Monitor; run: () => void };

export default function CommandPalette({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const { role } = useSession();
  const { snapshot } = useOverview();
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => { input.current?.focus(); }, []);

  const entries = useMemo<Entry[]>(() => {
    const go = (path: string) => () => { navigate(path); onClose(); };
    const text = query.trim().toLowerCase();
    const match = (...values: string[]) => !text || values.some(value => value.toLowerCase().includes(text));
    const pages: Entry[] = allPages(role).filter(page => match(page.name, page.path, ...(page.keywords ?? [])))
      .map(page => ({ id: page.path, group: 'Pages', label: page.name, hint: page.group, icon: page.icon as typeof Monitor, run: go(page.path) }));
    const operational = hasOperationalAccess(role);
    const devices: Entry[] = operational
      ? (snapshot?.devices ?? []).filter(device => text && match(device.pc_number, device.device_name, device.device_id, device.lab_name))
          .slice(0, 8).map(device => ({
            id: `pc:${device.device_id}`, group: 'Workstations', label: `${device.pc_number} · ${device.lab_name}`,
            hint: device.online ? 'Online' : 'Offline', icon: Monitor, run: go(`/activity?device=${encodeURIComponent(device.device_id)}`),
          }))
      : [];
    const labs: Entry[] = operational
      ? (snapshot?.labs ?? []).filter(lab => text && match(lab.name, lab.lab_id)).slice(0, 5)
          .map(lab => ({ id: `lab:${lab.lab_id}`, group: 'Laboratories', label: lab.name, icon: Building2, run: go('/labs') }))
      : [];
    const ask: Entry[] = operational && text ? [{ id: 'copilot', group: 'Assistant', label: `Ask Lab Copilot: “${query.trim()}”`, icon: Sparkles, run: () => {
      navigate(`/copilot?q=${encodeURIComponent(query.trim())}`);
      onClose();
    } }] : [];
    return [...pages, ...devices, ...labs, ...ask];
  }, [query, role, snapshot, navigate, onClose]);

  const selected = Math.min(active, Math.max(0, entries.length - 1));

  function onKey(event: React.KeyboardEvent) {
    if (event.key === 'Escape') onClose();
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive(Math.min(selected + 1, entries.length - 1)); }
    if (event.key === 'ArrowUp') { event.preventDefault(); setActive(Math.max(selected - 1, 0)); }
    if (event.key === 'Enter') entries[selected]?.run();
  }

  let lastGroup = '';
  return (
    <>
      <div className="sg-overlay" onClick={onClose} />
      <div className="sg-palette" role="dialog" aria-modal="true" aria-label="Search" onKeyDown={onKey}>
        <div className="sg-palette-input">
          <Search size={20} color="var(--sg-muted, #64748B)" />
          <input ref={input} value={query} placeholder="Search pages, workstations, labs, or ask Copilot…" aria-label="Search"
            onChange={event => { setQuery(event.target.value); setActive(0); }} />
          <kbd className="sg-kbd">Esc</kbd>
        </div>
        <div className="sg-palette-list" role="listbox">
          {!entries.length && <div className="sg-empty">No matches.</div>}
          {entries.map((entry, index) => {
            const heading = entry.group !== lastGroup ? entry.group : '';
            lastGroup = entry.group;
            const Icon = entry.icon;
            return (
              <div key={entry.id}>
                {heading && <div className="sg-palette-group">{heading.toUpperCase()}</div>}
                <button type="button" role="option" aria-selected={index === selected} className={`sg-palette-item${index === selected ? ' is-active' : ''}`}
                  onMouseEnter={() => setActive(index)} onClick={entry.run}>
                  <Icon size={18} /><span>{entry.label}</span>{entry.hint && <small>{entry.hint}</small>}
                  {index === selected ? <CornerDownLeft size={15} /> : <ArrowRight size={15} opacity={0.3} />}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
}
