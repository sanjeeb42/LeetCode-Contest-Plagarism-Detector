import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import {
    Search, Code2, ExternalLink, Loader2, ChevronLeft, ChevronRight,
    Play, Copy, Check, X, FileCode, Users, AlertCircle
} from 'lucide-react';
import clsx from 'clsx';
import Prism from 'prismjs';
import 'prismjs/themes/prism-tomorrow.css';
import 'prismjs/components/prism-python';
import 'prismjs/components/prism-clike';
import 'prismjs/components/prism-c';
import 'prismjs/components/prism-cpp';
import 'prismjs/components/prism-java';
import 'prismjs/components/prism-javascript';
import 'prismjs/components/prism-rust';
import ReplayViewer from './ReplayViewer';

const API_BASE = import.meta.env.VITE_API_URL !== undefined ? import.meta.env.VITE_API_URL : '';

const LANG_DISPLAY = {
    python3: { label: 'Python', prism: 'python', badge: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
    cpp: { label: 'C++', prism: 'cpp', badge: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30' },
    java: { label: 'Java', prism: 'java', badge: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
    javascript: { label: 'JS', prism: 'javascript', badge: 'bg-yellow-500/15 text-yellow-300 border-yellow-500/30' },
    rust: { label: 'Rust', prism: 'rust', badge: 'bg-orange-500/15 text-orange-300 border-orange-500/30' },
    text: { label: 'Code', prism: 'clike', badge: 'bg-slate-500/15 text-slate-300 border-slate-500/30' },
};

const SubmissionsViewer = ({ contestSlug, submissionStatus }) => {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [page, setPage] = useState(1);
    const [searchInput, setSearchInput] = useState('');
    const [debouncedSearch, setDebouncedSearch] = useState('');
    const [questionFilter, setQuestionFilter] = useState('All');

    // Code modal state
    const [selectedUser, setSelectedUser] = useState(null);
    const [activeQuestion, setActiveQuestion] = useState('Q1');
    const [codeData, setCodeData] = useState(null);
    const [codeLoading, setCodeLoading] = useState(false);
    const [codeError, setCodeError] = useState(null);
    const [copied, setCopied] = useState(false);

    // Replay modal state
    const [replayTarget, setReplayTarget] = useState(null);

    useEffect(() => {
        const timer = setTimeout(() => {
            setDebouncedSearch(searchInput);
            setPage(1);
        }, 250);
        return () => clearTimeout(timer);
    }, [searchInput]);

    const fetchSubmissions = useCallback(async () => {
        setLoading(true);
        try {
            const resp = await axios.get(`${API_BASE}/api/submissions`, {
                params: {
                    contest_slug: contestSlug,
                    page,
                    limit: 50,
                    search: debouncedSearch,
                    question: questionFilter
                }
            });
            setData(resp.data);
        } catch (err) {
            console.error('Failed to fetch submissions list:', err);
            setData(null);
        } finally {
            setLoading(false);
        }
    }, [contestSlug, page, debouncedSearch, questionFilter]);

    useEffect(() => {
        fetchSubmissions();
    }, [fetchSubmissions, submissionStatus?.last_fetched, submissionStatus?.total_users]);

    const openCodeModal = async (user, qLabel) => {
        setSelectedUser(user);
        setActiveQuestion(qLabel);
    };

    useEffect(() => {
        if (!selectedUser || !activeQuestion) return;
        let cancelled = false;
        const loadCode = async () => {
            setCodeLoading(true);
            setCodeError(null);
            setCodeData(null);
            try {
                const resp = await axios.get(`${API_BASE}/api/submissions/code`, {
                    params: {
                        contest_slug: contestSlug,
                        username: selectedUser.username,
                        question_id: activeQuestion
                    }
                });
                if (!cancelled) setCodeData(resp.data);
            } catch (err) {
                if (!cancelled) {
                    setCodeError(err.response?.data?.error || 'Code not available for this question.');
                }
            } finally {
                if (!cancelled) setCodeLoading(false);
            }
        };
        loadCode();
        return () => { cancelled = true; };
    }, [selectedUser, activeQuestion, contestSlug]);

    useEffect(() => {
        if (codeData?.code) {
            Prism.highlightAll();
        }
    }, [codeData]);

    const handleCopy = () => {
        if (!codeData?.code) return;
        navigator.clipboard.writeText(codeData.code);
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
    };

    const questions = data?.questions?.length ? data.questions : ['Q1', 'Q2', 'Q3', 'Q4'];
    const users = data?.users || [];

    if (!loading && data && !data.fetched) {
        return (
            <div className="rounded-2xl border border-dashed border-white/10 bg-slate-900/40 p-12 text-center">
                <AlertCircle className="w-12 h-12 mx-auto mb-3 text-rose-400/70" />
                <h3 className="text-lg font-bold text-white mb-1">No Fetched Submissions Found</h3>
                <p className="text-sm text-slate-400 max-w-md mx-auto">
                    Use the <span className="text-blue-400 font-semibold">Fetch Submissions</span> button above to download contestant rankings and source code for <span className="font-mono text-slate-200">{contestSlug}</span>.
                </p>
            </div>
        );
    }

    return (
        <div className="space-y-5">
            {/* Toolbar: Search & Question Filter */}
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-slate-900/60 border border-white/10 rounded-2xl p-4 backdrop-blur-md">
                <div className="relative flex-1 max-w-md">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                        type="text"
                        value={searchInput}
                        onChange={(e) => setSearchInput(e.target.value)}
                        placeholder="Search by username, slug, or rank..."
                        className="w-full pl-10 pr-4 py-2 bg-black/40 border border-white/10 focus:border-cyan-500/60 rounded-xl text-sm text-white placeholder-slate-500 outline-none transition-colors"
                    />
                </div>

                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-mono uppercase tracking-wider text-slate-500 mr-1">Filter:</span>
                    {['All', ...questions].map((q) => {
                        const count = q === 'All'
                            ? submissionStatus?.total_users
                            : submissionStatus?.question_counts?.[q];
                        const isActive = questionFilter === q;
                        return (
                            <button
                                key={q}
                                onClick={() => {
                                    setQuestionFilter(q);
                                    setPage(1);
                                }}
                                className={clsx(
                                    'px-3 py-1.5 rounded-lg text-xs font-mono font-bold transition-all border',
                                    isActive
                                        ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/50'
                                        : 'bg-black/30 text-slate-400 border-white/10 hover:text-white hover:border-white/20'
                                )}
                            >
                                {q}
                                {count !== undefined && (
                                    <span className="ml-1.5 opacity-70">({count})</span>
                                )}
                            </button>
                        );
                    })}
                </div>
            </div>

            {/* Users Table */}
            <div className="rounded-2xl border border-white/10 bg-slate-900/60 backdrop-blur-md overflow-hidden shadow-2xl">
                {loading ? (
                    <div className="py-24 flex flex-col items-center justify-center">
                        <Loader2 className="w-8 h-8 text-cyan-400 animate-spin mb-3" />
                        <p className="text-xs font-mono text-slate-400">Loading user submissions...</p>
                    </div>
                ) : users.length === 0 ? (
                    <div className="py-16 text-center text-slate-400 text-sm">
                        No users match your current filter.
                    </div>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left border-collapse">
                            <thead>
                                <tr className="border-b border-white/10 bg-black/40 text-[11px] font-mono uppercase tracking-wider text-slate-400">
                                    <th className="py-3.5 px-4 w-20">Rank</th>
                                    <th className="py-3.5 px-4">Contestant</th>
                                    {questions.map((q) => (
                                        <th key={q} className="py-3.5 px-4 text-center">{q}</th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-white/5 text-sm">
                                {users.map((u) => (
                                    <tr key={`${u.rank}-${u.username}`} className="hover:bg-white/[0.03] transition-colors">
                                        <td className="py-3 px-4 font-mono text-emerald-400 font-bold">
                                            #{u.rank}
                                        </td>
                                        <td className="py-3 px-4">
                                            <div className="flex items-center gap-2">
                                                <span className="font-mono font-semibold text-white">
                                                    {u.username}
                                                </span>
                                                {u.slug && u.slug !== u.username && (
                                                    <span className="text-xs font-mono text-slate-500">
                                                        ({u.slug})
                                                    </span>
                                                )}
                                                <a
                                                    href={`https://leetcode.com/u/${u.slug || u.username}/`}
                                                    target="_blank"
                                                    rel="noopener noreferrer"
                                                    className="text-slate-500 hover:text-cyan-400 transition-colors"
                                                    title="Open LeetCode Profile"
                                                >
                                                    <ExternalLink className="w-3.5 h-3.5" />
                                                </a>
                                            </div>
                                        </td>
                                        {questions.map((q) => {
                                            const sub = u.submissions?.[q];
                                            if (!sub || (!sub.has_code && !sub.submission_id)) {
                                                return (
                                                    <td key={q} className="py-3 px-4 text-center text-slate-600 font-mono">
                                                        —
                                                    </td>
                                                );
                                            }
                                            if (!sub.has_code && sub.submission_id) {
                                                return (
                                                    <td key={q} className="py-3 px-4 text-center">
                                                        <a
                                                            href={`https://leetcode.com/submissions/detail/${sub.submission_id}/`}
                                                            target="_blank"
                                                            rel="noopener noreferrer"
                                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-mono bg-slate-800 text-slate-400 border border-white/10 hover:text-white"
                                                            title="Code not cached, open on LeetCode"
                                                        >
                                                            <span>ID</span>
                                                            <ExternalLink className="w-3 h-3" />
                                                        </a>
                                                    </td>
                                                );
                                            }
                                            const langInfo = LANG_DISPLAY[sub.language] || LANG_DISPLAY.text;
                                            return (
                                                <td key={q} className="py-3 px-4 text-center">
                                                    <button
                                                        onClick={() => openCodeModal(u, q)}
                                                        className={clsx(
                                                            'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-mono font-semibold border transition-all hover:scale-105 active:scale-95',
                                                            langInfo.badge
                                                        )}
                                                        title={`View ${q} code (${sub.code_length} chars)`}
                                                    >
                                                        <Code2 className="w-3.5 h-3.5" />
                                                        <span>{langInfo.label}</span>
                                                    </button>
                                                </td>
                                            );
                                        })}
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}

                {/* Pagination */}
                {data && data.total_pages > 0 && (
                    <div className="flex flex-col sm:flex-row items-center justify-between gap-3 px-4 py-3.5 border-t border-white/10 bg-black/30 text-xs font-mono text-slate-400">
                        <div>
                            Showing <span className="text-white font-bold">{users.length}</span> of{' '}
                            <span className="text-white font-bold">{data.filtered_users}</span> matching users
                            {data.filtered_users !== data.total_users && ` (${data.total_users} total fetched)`}
                        </div>
                        <div className="flex items-center gap-2">
                            <button
                                onClick={() => setPage((p) => Math.max(1, p - 1))}
                                disabled={page <= 1}
                                className="px-3 py-1.5 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 disabled:opacity-40 disabled:cursor-not-allowed inline-flex items-center gap-1 text-white"
                            >
                                <ChevronLeft className="w-3.5 h-3.5" />
                                Prev
                            </button>
                            <span className="px-2">
                                Page <span className="text-white font-bold">{data.page}</span> / {data.total_pages}
                            </span>
                            <button
                                onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
                                disabled={page >= data.total_pages}
                                className="px-3 py-1.5 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 disabled:opacity-40 disabled:cursor-not-allowed inline-flex items-center gap-1 text-white"
                            >
                                Next
                                <ChevronRight className="w-3.5 h-3.5" />
                            </button>
                        </div>
                    </div>
                )}
            </div>

            {/* Code & Replay Modal */}
            {selectedUser && (
                <div className="fixed inset-0 z-[100] bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
                    <div className="w-full max-w-4xl max-h-[90vh] flex flex-col rounded-2xl border border-white/15 bg-[#0f1117] shadow-2xl overflow-hidden">
                        {/* Modal Header */}
                        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-white/10 bg-black/40">
                            <div className="flex items-center gap-3">
                                <div className="p-2 rounded-lg bg-cyan-500/15 text-cyan-400">
                                    <FileCode className="w-5 h-5" />
                                </div>
                                <div>
                                    <div className="flex items-center gap-2">
                                        <span className="font-mono font-bold text-white text-base">
                                            {selectedUser.username}
                                        </span>
                                        <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 text-xs font-mono font-bold">
                                            Rank #{selectedUser.rank}
                                        </span>
                                    </div>
                                    <span className="text-xs font-mono text-slate-400">
                                        Contest: {contestSlug}
                                    </span>
                                </div>
                            </div>

                            <div className="flex items-center gap-2">
                                <button
                                    onClick={() => setReplayTarget({
                                        contestSlug,
                                        questionId: activeQuestion,
                                        username: selectedUser.username,
                                        userSlug: selectedUser.slug
                                    })}
                                    className="px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-300 text-xs font-bold inline-flex items-center gap-1.5 transition-colors"
                                >
                                    <Play className="w-3.5 h-3.5" />
                                    Typing Replay
                                </button>
                                <button
                                    onClick={() => setSelectedUser(null)}
                                    className="p-1.5 rounded-lg bg-white/5 hover:bg-white/10 text-slate-400 hover:text-white transition-colors"
                                >
                                    <X className="w-5 h-5" />
                                </button>
                            </div>
                        </div>

                        {/* Question Switcher Tabs */}
                        <div className="flex items-center justify-between px-5 py-2.5 border-b border-white/10 bg-slate-900/60">
                            <div className="flex items-center gap-2">
                                {questions.map((q) => {
                                    const sub = selectedUser.submissions?.[q];
                                    const hasCode = sub?.has_code;
                                    return (
                                        <button
                                            key={q}
                                            onClick={() => setActiveQuestion(q)}
                                            className={clsx(
                                                'px-3 py-1 rounded-lg text-xs font-mono font-bold transition-all border',
                                                activeQuestion === q
                                                    ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/50'
                                                    : hasCode
                                                        ? 'bg-white/5 text-slate-300 border-white/10 hover:bg-white/10'
                                                        : 'bg-transparent text-slate-600 border-transparent hover:text-slate-400'
                                            )}
                                        >
                                            {q} {hasCode ? '•' : ''}
                                        </button>
                                    );
                                })}
                            </div>

                            {codeData && (
                                <div className="flex items-center gap-2">
                                    {codeData.submission_id && (
                                        <a
                                            href={`https://leetcode.com/submissions/detail/${codeData.submission_id}/`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 text-xs font-mono text-slate-300 inline-flex items-center gap-1"
                                        >
                                            <span>#{codeData.submission_id}</span>
                                            <ExternalLink className="w-3 h-3" />
                                        </a>
                                    )}
                                    <button
                                        onClick={handleCopy}
                                        className="px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 text-xs font-mono text-slate-300 inline-flex items-center gap-1.5"
                                    >
                                        {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                                        <span>{copied ? 'Copied' : 'Copy'}</span>
                                    </button>
                                </div>
                            )}
                        </div>

                        {/* Code Body */}
                        <div className="flex-1 overflow-auto p-4 bg-[#1d1f21]">
                            {codeLoading ? (
                                <div className="py-16 flex flex-col items-center justify-center">
                                    <Loader2 className="w-7 h-7 text-cyan-400 animate-spin mb-2" />
                                    <span className="text-xs font-mono text-slate-400">Loading {activeQuestion} code...</span>
                                </div>
                            ) : codeError ? (
                                <div className="py-16 text-center text-slate-400 font-mono text-sm">
                                    {codeError}
                                </div>
                            ) : codeData?.code ? (
                                <pre className="!bg-transparent !m-0 !p-0 text-xs leading-relaxed">
                                    <code className={`language-${(LANG_DISPLAY[codeData.language] || LANG_DISPLAY.text).prism}`}>
                                        {codeData.code}
                                    </code>
                                </pre>
                            ) : null}
                        </div>
                    </div>
                </div>
            )}

            {/* Replay Viewer Modal */}
            {replayTarget && (
                <ReplayViewer
                    contestSlug={replayTarget.contestSlug}
                    questionId={replayTarget.questionId}
                    username={replayTarget.username}
                    userSlug={replayTarget.userSlug}
                    onClose={() => setReplayTarget(null)}
                />
            )}
        </div>
    );
};

export default SubmissionsViewer;
