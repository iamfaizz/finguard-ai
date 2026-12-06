import React, {useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {api} from '../api';
import {LineChart, Line, BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer} from 'recharts';

const money = (v: number | string) =>
    Number(v).toLocaleString('en-IN', {
        style: 'currency', currency: 'INR'
    });

function ForecastChart({dates, values}: {dates: string[]; values: number[]}) {
    const [view, setView] = useState<'daily' | 'weekly'>('weekly');
    const weekly: {week: string; amount: number}[] = [];
    for (let i = 0; i < values.length; i += 7) {
        const chunk = values.slice(i, i + 7);
        weekly.push({
            week: chunk.length === 7 ? `Week ${weekly.length + 1}` : `Last ${chunk.length} days`,
            amount: Math.round(chunk.reduce((a, b) => a + Number(b), 0) * 100) / 100
        });
    }
    const daily = dates.map((date, i) => ({date, amount: values[i]}));
    return <>
        <div>
            <button onClick={() => setView('weekly')} disabled={view === 'weekly'}>Weekly</button>
            <button onClick={() => setView('daily')} disabled={view === 'daily'}>Daily</button>
        </div>
        <ResponsiveContainer width="100%" height={240}>
            {view === 'weekly' ? (
                <BarChart data={weekly}>
                    <XAxis dataKey="week"/>
                    <YAxis/>
                    <Tooltip formatter={(v) => money(Number(v))}/>
                    <Bar dataKey="amount" fill="#2563eb"/>
                </BarChart>
            ) : (
                <LineChart data={daily}>
                    <XAxis dataKey="date"/>
                    <YAxis/>
                    <Tooltip formatter={(v) => money(Number(v))}/>
                    <Line dataKey="amount" stroke="#2563eb"/>
                </LineChart>
            )}
        </ResponsiveContainer>
    </>;
}

interface Forecast {
    forecast_days: number;
    total_predicted_spending: number;
    dates: string[];
    daily_predicted_spending: number[];
    low_confidence: boolean;
    confidence_note: string;
}

interface Goal {
    id: number;
    name: string;
    target: string;
    saved: string;
    target_date: string | null;
}

interface GoalPlan {
    name: string;
    required_monthly_inr: string;
    progress_pct: number;
    on_track: boolean;
}

const fmtDate = (d: string | null) =>
    d ? new Date(d.slice(0, 10) + 'T00:00:00').toLocaleDateString('en-IN',
        {day: 'numeric', month: 'short', year: 'numeric'}) : 'No target date';

function timeLeft(d: string | null) {
    if (!d) return '';
    const days = Math.ceil((new Date(d.slice(0, 10) + 'T00:00:00').getTime() - Date.now()) / 86400000);
    if (days < 0) return 'past due';
    if (days === 0) return 'due today';
    if (days < 45) return `${days} days left`;
    return `${Math.round(days / 30)} months left`;
}

export default function Planning() {
    const [name, setName] = useState('');
    const [target, setTarget] = useState('');
    const [saved, setSaved] = useState('0');
    const [date, setDate] = useState('');
    const [editing, setEditing] = useState<number | null>(null);
    const [message, setMessage] = useState('');
    const [busy, setBusy] = useState(false);
    const formRef = useRef<HTMLElement>(null);

    const forecast = useQuery<Forecast>({
        queryKey: ['forecast'],
        queryFn: async () => (await api.get('/forecast')).data,
        retry: false
    });

    const goals = useQuery<Goal[]>({
        queryKey: ['goals'],
        queryFn: async () => (await api.get('/goals')).data
    });

    const plan = useQuery<{goals: GoalPlan[]}>({
        queryKey: ['goal-plan'],
        queryFn: async () =>
            (await api.get('/api/advisor-tools/goal-status')).data,
        retry: false
    });

    function reset() {
        setName('');
        setTarget('');
        setSaved('0');
        setDate('');
        setEditing(null);
    }

    async function save(e: React.FormEvent) {
        e.preventDefault();
        setBusy(true);
        try {
            const body = {
                name, target: Number(target),
                saved: Number(saved), target_date: date
            };
            if (editing !== null)
                await api.put(`/goals/${editing}`, body);
            else
                await api.post('/goals', body);

            reset();
            setMessage('Goal saved successfully');
            await Promise.all([goals.refetch(), plan.refetch()]);
        } catch {
            setMessage('Unable to save goal');
        } finally {
            setBusy(false);
        }
    }

    async function remove(id: number) {
        if (!window.confirm('Delete this goal?')) return;
        try {
            await api.delete(`/goals/${id}`);
            reset();
            setMessage('Goal deleted');
            await Promise.all([goals.refetch(), plan.refetch()]);
        } catch {
            setMessage('Unable to delete goal');
        }
    }

    const goalList = goals.data ?? [];
    const plans = plan.data?.goals ?? [];
    const totalSaved = goalList.reduce((a, g) => a + Number(g.saved), 0);
    const totalTarget = goalList.reduce((a, g) => a + Number(g.target), 0);

    return <section>
        <article>
            <h2>Spending forecast</h2>
            <button onClick={() => forecast.refetch()}>
                Refresh forecast
            </button>

            {forecast.isLoading && <p>Loading forecast...</p>}
            {forecast.isError &&
                <p>Forecast unavailable. Upload transaction history and retry.</p>}

            {forecast.data && (forecast.data.dates.length > 0 ? <>
                <h3>{forecast.data.forecast_days}-day estimated spending</h3>
                <strong>{money(forecast.data.total_predicted_spending)}</strong>
                <p>{forecast.data.low_confidence ?
                    'Low confidence' : 'Forecast available'}</p>
                <p>{forecast.data.confidence_note}</p>

                <ForecastChart dates={forecast.data.dates}
                               values={forecast.data.daily_predicted_spending}/>
            </> : <p>{forecast.data.confidence_note}</p>)}
        </article>

        <h2 className="section-title">Savings goals</h2>
        <div className="goals-layout">
            <article ref={formRef} className={editing !== null ? 'goal-form editing' : 'goal-form'}>
                <h3>{editing === null ? 'New goal' : 'Edit this goal'}</h3>
                <form onSubmit={save}>
                    <label>Goal name
                        <input required maxLength={100} value={name}
                            onChange={e => setName(e.target.value)}/>
                    </label>
                    <label>Target amount
                        <input type="number" required min="0.01"
                            step="0.01" value={target}
                            onChange={e => setTarget(e.target.value)}/>
                    </label>
                    <label>Saved amount
                        <input type="number" required min="0"
                            step="0.01" value={saved}
                            onChange={e => setSaved(e.target.value)}/>
                    </label>
                    <label>Target date
                        <input type="date" required value={date}
                            onChange={e => setDate(e.target.value)}/>
                    </label>
                    <div className="form-actions">
                        <button disabled={busy}>
                            {editing === null ? 'Create goal' : 'Update goal'}
                        </button>
                        {editing !== null &&
                            <button type="button" className="quiet" onClick={reset}>Cancel</button>}
                    </div>
                </form>
                <p aria-live="polite" className="note">{message}</p>
            </article>

            <article className="goal-list">
                <h3>Your goals</h3>
                {goalList.length > 0 && <p className="note">
                    Saved {money(totalSaved)} of {money(totalTarget)} across {goalList.length} {goalList.length === 1 ? 'goal' : 'goals'}.
                </p>}
                {goals.isLoading && <p className="empty">Loading goals...</p>}
                {goals.isError && <p role="alert">Unable to load goals.</p>}
                {goals.data && goalList.length === 0 &&
                    <p className="empty">No goals yet. Add one with the form to see your monthly target and progress.</p>}
                {plan.isError && goalList.length > 0 &&
                    <p className="note">Planning details are unavailable right now.</p>}

                {goalList.map((g, i) => {
                    const t = Number(g.target), sv = Number(g.saved);
                    const pct = Math.min(100, Math.round(t > 0 ? sv / t * 100 : 0));
                    const reached = sv >= t;
                    const pl = plans.find(x => x.name === g.name) ?? (plans.length === goalList.length ? plans[i] : undefined);
                    return <div key={g.id} className={editing === g.id ? 'goal-card editing' : 'goal-card'}>
                        <div className="goal-head">
                            <h4>{g.name}</h4>
                            {reached
                                ? <span className="badge safe">Goal reached</span>
                                : pl && <span className={pl.on_track ? 'badge safe' : 'badge warn'}>
                                    {pl.on_track ? 'On track' : 'Needs attention'}</span>}
                        </div>
                        <div className="bar" role="progressbar" aria-label="Goal progress"
                            aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
                            <span className={reached ? 'done' : ''} style={{width: `${pct}%`}}/>
                        </div>
                        <p className="goal-amounts"><strong>{money(g.saved)}</strong> of {money(g.target)} ({pct}%)</p>
                        <p className="note">{g.target_date ? `By ${fmtDate(g.target_date)}, ${timeLeft(g.target_date)}` : 'No target date'}</p>
                        {pl && !reached && <p>Monthly requirement: {money(pl.required_monthly_inr)}</p>}
                        <div className="goal-actions">
                            <button className="quiet" onClick={() => {
                                setEditing(g.id);
                                setName(g.name);
                                setTarget(g.target);
                                setSaved(g.saved);
                                setDate((g.target_date || '').slice(0, 10));
                                setMessage('');
                                formRef.current?.scrollIntoView({block: 'nearest'});
                            }}>Edit goal</button>
                            <button className="quiet" onClick={() => remove(g.id)}>Delete goal</button>
                        </div>
                    </div>;
                })}
            </article>
        </div>
    </section>;
}
