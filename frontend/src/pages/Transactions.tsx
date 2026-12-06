import React, {useEffect, useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {api} from '../api';

interface Tx {
    id: number;
    timestamp: string;
    amount: string;
    merchant: string;
    category: string | null;
    txn_type: string;
    status: string | null;
    risk_level: string | null;
    reason: string | null;
}

const PAGE = 50;
const CATEGORIES = ['Food', 'Groceries', 'Transport', 'Shopping', 'Bills and Utilities', 'Rent',
    'Entertainment', 'Health', 'Education', 'Travel', 'Transfers', 'Investments', 'Uncategorized'];

const money = (v: string | number) =>
    new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'}).format(Number(v));

const day = (ts: string) =>
    new Date(ts).toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'});

function StatusBadge({status}: {status: string | null}) {
    const s = status ?? 'cleared';
    const label: Record<string, string> = {
        flagged: 'Flagged', cleared: 'Cleared', pending_review: 'Pending',
        confirmed: 'Reported as fraud', dismissed: 'Marked as yours'
    };
    const cls = s === 'flagged' || s === 'confirmed' ? 'badge alert'
        : s === 'cleared' || s === 'dismissed' ? 'badge safe' : 'badge warn';
    return <span className={cls}>{label[s] ?? s}</span>;
}

export default function Transactions() {
    const [params, setParams] = useSearchParams();
    const view = params.get('view') === 'flagged' ? 'flagged' : 'all';
    const [input, setInput] = useState('');
    const [q, setQ] = useState('');
    const [category, setCategory] = useState('');
    const [rows, setRows] = useState<Tx[]>([]);
    const [hasMore, setHasMore] = useState(false);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(false);

    useEffect(() => {
        const t = setTimeout(() => setQ(input.trim()), 300);
        return () => clearTimeout(t);
    }, [input]);

    useEffect(() => {
        let cancelled = false;
        setLoading(true);
        setError(false);
        const request = view === 'flagged'
            ? api.get('/alerts', {params: {limit: 200}})
            : api.get('/transactions', {params: {q, category, limit: PAGE}});
        request
            .then(r => {
                if (cancelled) return;
                setRows(r.data);
                setHasMore(view === 'all' && r.data.length === PAGE);
            })
            .catch(() => { if (!cancelled) setError(true); })
            .finally(() => { if (!cancelled) setLoading(false); });
        return () => { cancelled = true; };
    }, [view, q, category]);

    async function loadMore() {
        setLoading(true);
        try {
            const r = await api.get('/transactions', {params: {q, category, limit: PAGE, offset: rows.length}});
            setRows(prev => [...prev, ...r.data]);
            setHasMore(r.data.length === PAGE);
        } catch {
            setError(true);
        } finally {
            setLoading(false);
        }
    }

    const setView = (v: 'all' | 'flagged') => setParams(v === 'flagged' ? {view: 'flagged'} : {});

    const visible = view === 'flagged'
        ? rows.filter(r => (!q || r.merchant.toLowerCase().includes(q.toLowerCase())) && (!category || r.category === category))
        : rows;

    return <main className="page">
        <h1>Transactions</h1>
        <div className="toolbar">
            <div className="views">
                <button className={view === 'all' ? '' : 'quiet'} aria-pressed={view === 'all'} onClick={() => setView('all')}>All transactions</button>
                <button className={view === 'flagged' ? '' : 'quiet'} aria-pressed={view === 'flagged'} onClick={() => setView('flagged')}>Flagged only</button>
            </div>
            <label>Search merchant
                <input value={input} onChange={e => setInput(e.target.value)} placeholder="For example, PowerGrid"/>
            </label>
            <label>Category
                <select value={category} onChange={e => setCategory(e.target.value)}>
                    <option value="">All categories</option>
                    {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
                </select>
            </label>
        </div>

        {error && <p role="alert">Could not load transactions. Check your connection and try again.</p>}

        <article>
            <div className="table-wrap">
                <table className="tx">
                    <thead>
                        <tr><th>Date</th><th>Merchant</th><th>Category</th><th className="num">Amount</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                        {visible.map(t => <tr key={t.id}>
                            <td>{day(t.timestamp)}</td>
                            <td>
                                {t.merchant}
                                {t.status === 'flagged' && t.reason && <div className="note">{t.reason}</div>}
                            </td>
                            <td>{t.category ?? 'Uncategorized'}</td>
                            <td className={t.txn_type === 'credit' ? 'num in' : 'num'}>
                                {t.txn_type === 'credit' ? '+' : ''}{money(t.amount)}
                            </td>
                            <td><StatusBadge status={t.status}/></td>
                        </tr>)}
                    </tbody>
                </table>
            </div>
            {loading && <p className="empty">Loading transactions...</p>}
            {!loading && !error && visible.length === 0 &&
                <p className="empty">No transactions match. Clear the search or pick another category, or <Link to="/">import a CSV on the dashboard</Link>.</p>}
            {!loading && hasMore && <button className="quiet" onClick={loadMore}>Load more</button>}
            {!loading && visible.length > 0 && <p className="note" aria-live="polite">Showing {visible.length} {visible.length === 1 ? 'transaction' : 'transactions'}.</p>}
        </article>
    </main>;
}
