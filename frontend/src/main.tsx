import Planning from './pages/Planning';
import AdvisorChat from './pages/AdvisorChat';
import Transactions from './pages/Transactions';
import React, {useState} from 'react';
import {createRoot} from 'react-dom/client';
import {BrowserRouter, Routes, Route, Navigate, Link, useNavigate, useLocation} from 'react-router-dom';
import {QueryClient, QueryClientProvider, useQuery, useQueryClient} from '@tanstack/react-query';
import {BarChart, Bar, Tooltip, ResponsiveContainer, LineChart, Line, XAxis, YAxis} from 'recharts';
import {api, saveTokens, logout} from './api';
import './style.css';

const money = (v: string | number) => new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'}).format(Number(v));

interface Point {name: string; value: string; month?: string}
interface Alert {id: number; merchant: string; amount: string; reason: string}
interface Dashboard {spend: string; income: string; savings_rate: string; alert_count: number; categories: Point[]; trend: Point[]; alerts: Alert[]}
type Verdict = 'confirmed' | 'dismissed';

function Auth({register = false}: {register?: boolean}) {
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [error, setError] = useState('');
  const nav = useNavigate();
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setError('');
    try {
      saveTokens((await api.post(register ? '/auth/register' : '/auth/login', {email, password})).data);
      nav('/');
    } catch { setError('Unable to continue. Check your credentials.'); }
  };
  return <main className="auth">
    <h1>FinGuard AI</h1>
    <h2>{register ? 'Create account' : 'Sign in'}</h2>
    <form onSubmit={submit}>
      <label>Email<input type="email" required value={email} onChange={e => setEmail(e.target.value)}/></label>
      <label>Password<input type="password" minLength={8} required value={password} onChange={e => setPassword(e.target.value)}/></label>
      <button>{register ? 'Register' : 'Login'}</button>
    </form>
    <p role="alert">{error}</p>
    <Link to={register ? '/login' : '/register'}>{register ? 'Sign in' : 'Create account'}</Link>
  </main>;
}

function Shell({children}: React.PropsWithChildren) {
  return <>
    <header>
      <strong>FinGuard AI</strong>
      <nav><Link to="/">Dashboard</Link><Link to="/transactions">Transactions</Link><Link to="/advisor-chat">AI Advisor</Link><button onClick={logout}>Logout</button></nav>
    </header>
    {children}
  </>;
}

function BackBar() {
  const nav = useNavigate();
  const loc = useLocation();
  return <div className="backbar">
    <button className="quiet" onClick={() => loc.key === 'default' ? nav('/') : nav(-1)}>Back</button>
  </div>;
}

function Attention({alerts, total, onFeedback}: {alerts: Alert[]; total: number; onFeedback: (id: number, v: Verdict) => void}) {
  if (!alerts.length) return <section className="clear"><strong>All clear.</strong> No flagged transactions.</section>;
  return <details className="attention">
    <summary><span>Needs your review</span><span className="count">{total}</span></summary>
    <div className="alert-list">
      {total > alerts.length && <p className="note">Showing the latest {alerts.length} of {total}. <Link to="/transactions?view=flagged">View all flagged transactions</Link></p>}
      {alerts.map(a => <div className="alert-row" key={a.id}>
        <div>
          <strong>{a.merchant}</strong><span className="amt">{money(a.amount)}</span>
          <p>{a.reason}</p>
        </div>
        <div>
          <button className="danger" onClick={() => onFeedback(a.id, 'confirmed')}>Report fraud</button>
          <button className="quiet" onClick={() => onFeedback(a.id, 'dismissed')}>It was me</button>
        </div>
      </div>)}
    </div>
  </details>;
}

function Summary({d}: {d: Dashboard}) {
  const inc = Number(d.income), sp = Number(d.spend), rate = Number(d.savings_rate);
  const savings: [string, string, string?] = inc <= 0
    ? ['Savings rate', 'No income yet', 'Import income transactions to see this']
    : rate < 0
      ? ['Savings rate', 'Overspent', `by ${money(sp - inc)}`]
      : ['Savings rate', `${rate.toFixed(1)}%`, 'of income kept'];
  const items: [string, string, string?][] = [
    ['Spending', money(d.spend), 'All imported transactions'],
    ['Income', money(d.income), 'All imported transactions'],
    savings,
    ['Flagged', String(d.alert_count), 'Transactions to review'],
  ];
  return <dl className="summary">{items.map(([k, v, n]) => <div key={k}><dt>{k}</dt><dd>{v}</dd>{n && <small>{n}</small>}</div>)}</dl>;
}

function Charts({d}: {d: Dashboard}) {
  const cats = d.categories.map(p => ({name: p.name, value: Number(p.value)})).sort((a, b) => b.value - a.value).slice(0, 6);
  const trend = d.trend.map(p => ({month: p.month, value: Number(p.value)}));
  return <section className="charts">
    <article>
      <h2>Spending by category</h2>
      {cats.length ? <ResponsiveContainer width="100%" height={cats.length * 44 + 16}>
        <BarChart data={cats} layout="vertical" margin={{left: 8, right: 16}}>
          <XAxis type="number" hide/>
          <YAxis type="category" dataKey="name" width={104} tickLine={false} axisLine={false}/>
          <Tooltip formatter={(v) => money(Number(v))}/>
          <Bar dataKey="value" fill="#2456d6" radius={[0, 4, 4, 0]}/>
        </BarChart>
      </ResponsiveContainer> : <p className="empty">No spending yet. Import a CSV below to see your categories.</p>}
    </article>
    <article>
      <h2>Monthly spending</h2>
      {trend.length ? <ResponsiveContainer width="100%" height={240}>
        <LineChart data={trend}>
          <XAxis dataKey="month" tickLine={false}/>
          <YAxis width={52} tickLine={false} tickFormatter={(v) => `₹${Math.round(Number(v) / 1000)}k`}/>
          <Tooltip formatter={(v) => money(Number(v))}/>
          <Line dataKey="value" stroke="#2456d6" strokeWidth={2} dot={{r: 3}}/>
        </LineChart>
      </ResponsiveContainer> : <p className="empty">No spending history yet.</p>}
    </article>
  </section>;
}

function Home() {
  const qc = useQueryClient();
  const {data, isLoading, isError, refetch} = useQuery<Dashboard>({queryKey: ['dashboard'], queryFn: async () => (await api.get('/dashboard')).data, refetchInterval: 10000});
  const [msg, setMsg] = useState('');
  const [note, setNote] = useState('');
  const upload = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    try {
      const r = await api.post('/transactions/upload', form);
      setMsg(`${r.data.imported} imported, ${r.data.duplicates} duplicates`);
      refetch(); qc.invalidateQueries({queryKey: ['forecast']}); qc.invalidateQueries({queryKey: ['goal-plan']});
    } catch { setMsg('Upload failed. Check CSV columns and values.'); }
  };
  const feedback = async (id: number, status: Verdict) => {
    try {
      await api.post(`/alerts/${id}/feedback`, {status});
      setNote(status === 'confirmed' ? 'Reported as fraud.' : 'Marked as your own transaction.');
      refetch();
    } catch { setNote('Could not save your answer. Try again.'); }
  };
  return <Shell><main className="page">
    <h1>Financial overview</h1>
    {isLoading ? <p className="skeleton">Loading dashboard…</p>
      : isError ? <p role="alert">Dashboard unavailable. <button onClick={() => refetch()}>Retry</button></p>
      : data && <>
        <Attention alerts={data.alerts} total={data.alert_count} onFeedback={feedback}/>
        <p className="note" aria-live="polite">{note}</p>
        <Summary d={data}/>
        <Charts d={data}/>
      </>}
    <section className="import-panel">
      <h2>Import transactions</h2>
      <form className="import" onSubmit={upload}>
        <label>Upload transaction CSV<input name="file" type="file" accept=".csv" required/></label>
        <button>Upload</button>
      </form>
      <p role="status" className="status">{msg}</p>
    </section>
    <Planning/>
  </main></Shell>;
}

class Boundary extends React.Component<React.PropsWithChildren, {failed: boolean}> {
  state = {failed: false};
  static getDerivedStateFromError() { return {failed: true}; }
  render() {
    return this.state.failed ? <main><h1>Something went wrong</h1><button onClick={() => location.reload()}>Reload</button></main> : this.props.children;
  }
}

function AdvisorGuard({children}: React.PropsWithChildren) { return localStorage.getItem('access') ? <>{children}</> : <Navigate to="/login" replace/>; }
function Guard() { return localStorage.getItem('access') ? <Home/> : <Navigate to="/login" replace/>; }

createRoot(document.getElementById('root')!).render(
  <Boundary><QueryClientProvider client={new QueryClient()}><BrowserRouter><Routes>
    <Route path="/login" element={<Auth/>}/>
    <Route path="/register" element={<Auth register/>}/>
    <Route path="/" element={<Guard/>}/>
    <Route path="/transactions" element={<AdvisorGuard><Shell><BackBar/><Transactions/></Shell></AdvisorGuard>}/>
    <Route path="/advisor-chat" element={<AdvisorGuard><Shell><BackBar/><AdvisorChat/></Shell></AdvisorGuard>}/>
    <Route path="*" element={<Navigate to="/"/>}/>
  </Routes></BrowserRouter></QueryClientProvider></Boundary>
);
