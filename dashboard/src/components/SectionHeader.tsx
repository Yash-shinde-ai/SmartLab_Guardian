import type { ReactNode } from 'react';

type SectionHeaderProps = {
    title: string;
    eyebrow?: string;
    action?: ReactNode;
};

export default function SectionHeader({ title, eyebrow, action }: SectionHeaderProps) {
    return (
        <div className="mb-5 flex items-end justify-between gap-3">
            <div>
                {eyebrow && (
                    <div className="text-[10px] font-semibold uppercase tracking-[0.28em] text-cyan-300/80">{eyebrow}</div>
                )}
                <h2 className="text-xl font-black tracking-tight text-white">{title}</h2>
            </div>
            {action}
        </div>
    );
}
