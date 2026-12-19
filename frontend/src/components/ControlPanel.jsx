import React, { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import {
    Loader2,
    Download,
    CheckCircle,
    AlertCircle,
    Scan,
    Bot,
    ExternalLink,
    Database,
    Clock,
    Key
} from 'lucide-react';
import { motion } from 'framer-motion';
import { Link } from 'react-router-dom';
import clsx from 'clsx';

const ControlPanel = ({ onRefresh, contestSlug, submissionStatus }) => {
    const [taskStatus, setTaskStatus] = useState({
        fetch: { status: 'idle', progress: 0 },
        top500_scan: { status: 'idle', progress: 0 }
    });
    const [scanElapsed, setScanElapsed] = useState(0);
    const [scanTotalTime, setScanTotalTime] = useState(null);
    const [userLimit, setUserLimit] = useState(500);
    const [scanStart, setScanStart] = useState(1);
    const [scanLimit, setScanLimit] = useState(500);
    const [selectedQuestions, setSelectedQuestions] = useState(['Q2', 'Q3', 'Q4']);
    const activePollsRef = useRef({});

    useEffect(() => {
        if (!submissionStatus?.task_status) return;
        const live = submissionStatus.task_status;
        ['fetch', 'top500_scan'].forEach((taskName) => {
            if (live[taskName]?.status === 'running' && !activePollsRef.current[taskName]) {
                setTaskStatus(prev => ({
                    ...prev,
                    [taskName]: { status: 'running', progress: live[taskName].progress || 0 }
                }));
                pollStatus(taskName);
            }
        });
    }, [submissionStatus]);

    useEffect(() => {
        return () => {
            Object.values(activePollsRef.current).forEach(clearInterval);
        };
    }, []);

    useEffect(() => {
        let timer;
        if (taskStatus.top500_scan.status === 'running') {
            timer = setInterval(() => {
                setScanElapsed(prev => prev + 1);
            }, 1000);
        }
        return () => {
            if (timer) clearInterval(timer);
        };
    }, [taskStatus.top500_scan.status]);

    const formatDuration = (seconds) => {
        if (seconds < 60) return `${seconds}s`;
        const mins = Math.floor(seconds / 60);
        const remSecs = seconds % 60;
        return `${mins}m ${remSecs}s`;
    };

    const pollStatus = async (taskName) => {
        if (activePollsRef.current[taskName]) {
            clearInterval(activePollsRef.current[taskName]);
        }
        const interval = setInterval(async () => {
            try {
                const resp = await axios.get(`${import.meta.env.VITE_API_URL !== undefined ? import.meta.env.VITE_API_URL : ''}/api/status?contest_slug=${contestSlug}`);
                const statusData = resp.data[taskName];
                const status = statusData.status;
                const progress = statusData.progress;

                setTaskStatus(prev => ({
                    ...prev,
                    [taskName]: { status, progress }
                }));

                if (status === 'success' || status === 'error') {
                    clearInterval(interval);
                    delete activePollsRef.current[taskName];
                    if (status === 'success') {
                        if (taskName === 'top500_scan') {
                            setScanElapsed(curr => {
                                setScanTotalTime(curr);
                                return curr;
                            });
                        }
                        if (onRefresh) onRefresh();
                        setTimeout(() => setTaskStatus(prev => ({ ...prev, [taskName]: { status: 'idle', progress: 0 } })), 4000);
                    } else {
                        alert(`${taskName} failed: ${resp.data[taskName].message}`);
                        setTaskStatus(prev => ({ ...prev, [taskName]: { status: 'idle', progress: 0 } }));
                    }
                }
            } catch (e) {
                clearInterval(interval);
                delete activePollsRef.current[taskName];
                console.error("Polling error", e);
                setTaskStatus(prev => ({ ...prev, [taskName]: { status: 'error', progress: 0 } }));
            }
        }, 1000);
        activePollsRef.current[taskName] = interval;
    };

    const formatLastFetched = (ts) => {
        if (!ts) return '';
        const d = new Date(ts * 1000);
        return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    };

    const isFetched = Boolean(submissionStatus?.fetched);
    const isFetching = taskStatus.fetch.status === 'running';

    const triggerTask = async (task, endpoint, payload = {}) => {
        if (task === 'top500_scan') {
            setScanElapsed(0);
            setScanTotalTime(null);
        }
        setTaskStatus(prev => ({ ...prev, [task]: { status: 'running', progress: 0 } }));

        try {
            await axios.post(`${import.meta.env.VITE_API_URL !== undefined ? import.meta.env.VITE_API_URL : ''}/api/${endpoint}`, { contest_slug: contestSlug, ...payload });
            pollStatus(task);
        } catch (error) {
            console.error(error);
            alert(`${task} failed: ` + (error.response?.data?.error || error.message));
            setTaskStatus(prev => ({ ...prev, [task]: { status: 'idle', progress: 0 } }));
        }
    };

    return (
        <div className="space-y-6 mb-10">
            {/* Step 1: Fetch Contest Submissions */}
            <div className={clsx(
                "relative overflow-hidden rounded-2xl border p-6 backdrop-blur-xl transition-all",
                isFetching
                    ? "border-blue-500/40 bg-blue-500/10"
                    : isFetched
                        ? "border-emerald-500/30 bg-emerald-500/5"
                        : "border-rose-500/30 bg-rose-500/5"
            )}>
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                    <div className="flex items-start sm:items-center gap-3.5">
                        <div className={clsx(
                            "p-2.5 rounded-xl shrink-0",
                            isFetching
                                ? "bg-blue-500/20 text-blue-400"
                                : isFetched
                                    ? "bg-emerald-500/20 text-emerald-400"
                                    : "bg-rose-500/20 text-rose-400"
                        )}>
                            {isFetching ? (
                                <Loader2 className="w-5 h-5 animate-spin" />
                            ) : isFetched ? (
                                <CheckCircle className="w-5 h-5" />
                            ) : (
                                <AlertCircle className="w-5 h-5" />
                            )}
                        </div>
                        <div>
                            <div className="flex flex-wrap items-center gap-2">
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-blue-500/20 text-blue-300 border border-blue-500/30 uppercase">
                                    Step 1
                                </span>
                                <h3 className="text-base font-bold text-white">
                                    {isFetching
                                        ? `Fetching Submissions... ${taskStatus.fetch.progress || 0}%`
                                        : isFetched
                                            ? "Submissions Fetched & Ready"
                                            : "Fetch Contest Submissions"}
                                </h3>
                                {!isFetched && !isFetching && (
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-rose-500/20 text-rose-300 border border-rose-500/30">
                                        NO DATA
                                    </span>
                                )}
                            </div>
                            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400 mt-1 font-mono">
                                {isFetched ? (
                                    <>
                                        <span className="flex items-center gap-1.5 text-slate-300">
                                            <Database className="w-3.5 h-3.5 text-emerald-400" />
                                            {submissionStatus.total_users} users • {submissionStatus.total_submissions} code submissions
                                        </span>
                                        {submissionStatus.last_fetched && (
                                            <span className="flex items-center gap-1.5">
                                                <Clock className="w-3.5 h-3.5 text-slate-500" />
                                                Last fetched {formatLastFetched(submissionStatus.last_fetched)}
                                            </span>
                                        )}
                                    </>
                                ) : (
                                    <span>
                                        Download contest rankings and user code first to browse submissions and run Keyword or AI scans.
                                    </span>
                                )}
                            </div>
                        </div>
                    </div>

                    <div className="flex items-center gap-2.5 shrink-0">
                        <div className="flex items-center gap-1.5 bg-slate-900/80 border border-white/10 rounded-xl px-3 py-1.5">
                            <span className="text-[10px] text-slate-400 font-mono uppercase">Users</span>
                            <input
                                type="number"
                                min="25"
                                max="12500"
                                step="25"
                                value={userLimit}
                                onChange={(e) => setUserLimit(e.target.value === '' ? '' : parseInt(e.target.value))}
                                className="w-20 bg-transparent text-white font-mono text-xs outline-none text-center"
                                title="Number of top ranked users to fetch"
                            />
                        </div>
                        <button
                            onClick={() => triggerTask('fetch', 'fetch', { users: userLimit || 500 })}
                            disabled={isFetching}
                            className={clsx(
                                "px-4 py-2 rounded-xl text-xs font-bold transition-all inline-flex items-center gap-2 whitespace-nowrap active:scale-95",
                                isFetching
                                    ? "bg-blue-500/30 text-blue-200 cursor-wait"
                                    : isFetched
                                        ? "bg-white/10 hover:bg-white/15 text-white border border-white/10"
                                        : "bg-blue-600 hover:bg-blue-500 text-white shadow-lg shadow-blue-500/20"
                            )}
                        >
                            {isFetching ? (
                                <>
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                    <span>Fetching ({taskStatus.fetch.progress || 0}%)</span>
                                </>
                            ) : (
                                <>
                                    <Download className="w-3.5 h-3.5" />
                                    <span>{isFetched ? "Fetch More Users" : "Fetch Submissions"}</span>
                                </>
                            )}
                        </button>
                    </div>
                </div>

                {isFetching && (
                    <div className="absolute bottom-0 left-0 w-full h-1 bg-slate-800">
                        <motion.div
                            className="h-full bg-blue-500"
                            initial={{ width: 0 }}
                            animate={{ width: `${taskStatus.fetch.progress || 0}%` }}
                            transition={{ type: "spring", stiffness: 50, damping: 20 }}
                        />
                    </div>
                )}
            </div>

            {/* Step 2: Keyword & AI Scanners */}
            <div className="p-6 md:p-8 rounded-2xl border border-amber-500/30 bg-gradient-to-br from-amber-500/10 via-slate-900/80 to-slate-900/90 shadow-2xl backdrop-blur-xl relative overflow-hidden group">
                <div className="absolute top-0 right-0 w-96 h-96 bg-amber-500/10 rounded-full blur-3xl pointer-events-none group-hover:bg-amber-500/15 transition-all duration-700" />
                
                <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6 pb-6 border-b border-white/10">
                    <div>
                        <div className="flex items-center gap-2 mb-2">
                            <span className="px-2.5 py-0.5 bg-amber-500/20 text-amber-400 border border-amber-500/30 text-[10px] font-mono font-bold rounded-full tracking-wider uppercase">
                                Step 2 • Scanners
                            </span>
                            <span className="text-xs text-gray-400 font-mono">AI Suspects & Keyword Cheaters</span>
                        </div>
                        <h3 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2.5">
                            <Scan className="w-6 h-6 text-amber-400" />
                            Run Detection Scans
                        </h3>
                        <p className="text-sm text-gray-400 mt-1 max-w-xl">
                            Scan typing replays for AI/paste suspects or jump to Keyword Cheaters to match leaked strings across fetched submissions.
                        </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-3">
                        <Link
                            to={`/contest/${contestSlug}/keyword-suspects`}
                            className="px-4 py-2.5 bg-red-500/15 hover:bg-red-500/25 border border-red-500/30 text-red-300 hover:text-white text-xs font-bold rounded-xl inline-flex items-center gap-2 transition-all duration-200 active:scale-95"
                        >
                            <Key className="w-4 h-4 text-red-400" />
                            <span>Keyword Cheaters</span>
                            <ExternalLink className="w-3.5 h-3.5 opacity-60" />
                        </Link>

                        <Link
                            to={`/contest/${contestSlug}/ai-suspects`}
                            className="px-4 py-2.5 bg-white/5 hover:bg-white/10 border border-white/10 text-gray-300 hover:text-white text-xs font-semibold rounded-xl inline-flex items-center gap-2 transition-all duration-200 active:scale-95"
                        >
                            <Bot className="w-4 h-4 text-amber-400" />
                            <span>AI Suspects</span>
                            <ExternalLink className="w-3.5 h-3.5 opacity-60" />
                        </Link>

                        <button
                            onClick={() => triggerTask('top500_scan', 'top500_scan', { 
                                limit: scanLimit || 500, 
                                start_rank: scanStart || 1, 
                                questions: selectedQuestions.length > 0 ? selectedQuestions : ["Q2", "Q3", "Q4"] 
                            })}
                            disabled={taskStatus.top500_scan.status === 'running'}
                            className={clsx(
                                "px-6 py-2.5 rounded-xl text-sm font-bold shadow-lg transition-all duration-200 inline-flex items-center gap-2 whitespace-nowrap active:scale-95",
                                taskStatus.top500_scan.status === 'running' 
                                    ? "bg-amber-500/30 text-amber-200 cursor-wait"
                                    : "bg-gradient-to-r from-amber-500 to-amber-600 hover:from-amber-400 hover:to-amber-500 text-black shadow-amber-500/20"
                            )}
                        >
                            {taskStatus.top500_scan.status === 'running' ? (
                                <>
                                    <Loader2 className="w-4 h-4 animate-spin text-black" />
                                    <span>Scanning... {taskStatus.top500_scan.progress}% ({formatDuration(scanElapsed)})</span>
                                </>
                            ) : scanTotalTime !== null ? (
                                <>
                                    <Scan className="w-4 h-4 text-black stroke-[2.5]" />
                                    <span>Scan Finished ({formatDuration(scanTotalTime)})</span>
                                </>
                            ) : (
                                <>
                                    <Scan className="w-4 h-4 text-black stroke-[2.5]" />
                                    <span>Start AI Scan</span>
                                </>
                            )}
                        </button>
                    </div>
                </div>

                {/* Scan Options / Configuration */}
                <div className="relative z-10 pt-5 flex flex-wrap items-center gap-6 text-sm">
                    <div className="flex items-center gap-3">
                        <div className="flex flex-col">
                            <label className="text-[10px] text-gray-400 font-mono font-bold mb-1 uppercase tracking-wider">Start Rank</label>
                            <input
                                type="number"
                                min="1"
                                value={scanStart}
                                onChange={(e) => setScanStart(e.target.value === '' ? '' : parseInt(e.target.value))}
                                className="w-20 bg-slate-900/90 border border-white/10 hover:border-amber-500/50 rounded-lg text-white font-mono text-xs px-2.5 py-1.5 outline-none focus:border-amber-500 transition-colors"
                            />
                        </div>
                        <span className="text-gray-500 font-mono pt-4">to</span>
                        <div className="flex flex-col">
                            <label className="text-[10px] text-gray-400 font-mono font-bold mb-1 uppercase tracking-wider">End Rank</label>
                            <input
                                type="number"
                                min="1"
                                value={scanLimit}
                                onChange={(e) => setScanLimit(e.target.value === '' ? '' : parseInt(e.target.value))}
                                className="w-24 bg-slate-900/90 border border-white/10 hover:border-amber-500/50 rounded-lg text-white font-mono text-xs px-2.5 py-1.5 outline-none focus:border-amber-500 transition-colors"
                            />
                        </div>
                    </div>

                    <div className="h-8 w-px bg-white/10 hidden sm:block" />

                    <div className="flex flex-col">
                        <label className="text-[10px] text-gray-400 font-mono font-bold mb-1 uppercase tracking-wider">Target Questions</label>
                        <div className="flex items-center gap-2">
                            {['Q1', 'Q2', 'Q3', 'Q4'].map(q => {
                                const isChecked = selectedQuestions.includes(q);
                                return (
                                    <button
                                        type="button"
                                        key={q}
                                        onClick={() => {
                                            if (isChecked) {
                                                setSelectedQuestions(selectedQuestions.filter(x => x !== q));
                                            } else {
                                                setSelectedQuestions([...selectedQuestions, q]);
                                            }
                                        }}
                                        className={clsx(
                                            "px-2.5 py-1 rounded-md text-xs font-mono font-bold transition-all duration-200 border",
                                            isChecked 
                                                ? "bg-amber-500/20 border-amber-500/50 text-amber-300 shadow-[0_0_8px_rgba(245,158,11,0.2)]" 
                                                : "bg-slate-900/60 border-white/10 text-gray-400 hover:text-white hover:border-white/20"
                                        )}
                                    >
                                        {q}
                                    </button>
                                );
                            })}
                        </div>
                    </div>
                </div>

                {taskStatus.top500_scan.status === 'running' && (
                    <div className="absolute bottom-0 left-0 w-full h-1.5 bg-slate-800 z-20">
                        <motion.div
                            className="h-full bg-gradient-to-r from-amber-500 to-amber-300 shadow-[0_0_12px_rgba(245,158,11,0.5)]"
                            initial={{ width: 0 }}
                            animate={{ width: `${taskStatus.top500_scan.progress || 0}%` }}
                            transition={{ type: "spring", stiffness: 50, damping: 20 }}
                        />
                    </div>
                )}
            </div>
        </div>
    );
};

export default ControlPanel;
