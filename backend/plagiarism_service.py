import os
import json
import csv
import subprocess
import requests
import shutil
import re
from collections import defaultdict
import s3_storage_service as s3

# --- CONFIGURATION ---
# Base directory is the folder containing this file (backend/), so resource
# paths resolve correctly regardless of the working directory used to start
# the server (e.g. `python backend/server.py` from the project root).
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JPLAG_JAR = os.path.join(BASE_DIR, "jplag.jar")
# Using a specific version of JPlag compatible with Java 8+
JPLAG_URL = "https://github.com/jplag/jplag/releases/download/v2.12.1-SNAPSHOT/jplag-2.12.1-SNAPSHOT-jar-with-dependencies.jar"

def get_paths(contest_slug):
    output_dir = os.path.join(BASE_DIR, "resources", f"contest_report_{contest_slug}")
    csv_file = os.path.join(output_dir, "submission_matrix.csv")
    submissions_dir = os.path.join(output_dir, "submissions")
    jplag_results_dir = os.path.join(output_dir, "jplag_results")
    return output_dir, csv_file, submissions_dir, jplag_results_dir

# Union-Find Data Structure
class UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, i):
        if i not in self.parent:
            self.parent[i] = i
        if self.parent[i] != i:
            self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i, j):
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i != root_j:
            self.parent[root_i] = root_j
            return True
        return False
        
    def get_clusters(self):
        clusters = defaultdict(list)
        for node in self.parent:
            root = self.find(node)
            clusters[root].append(node)
        return dict(clusters)

def setup_jplag():
    if not os.path.exists(JPLAG_JAR):
        print(f"[*] JPlag JAR not found. Downloading from {JPLAG_URL}...")
        try:
            resp = requests.get(JPLAG_URL, stream=True)
            resp.raise_for_status()
            with open(JPLAG_JAR, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)
            print("[✓] JPlag downloaded successfully.")
        except Exception as e:
            print(f"!! Failed to download JPlag: {e}")
            return False
    return True

def detect_language(code_snippet):
    if "public class" in code_snippet or "class Solution" in code_snippet and "public" in code_snippet:
        return "java"
    if "#include" in code_snippet or "class Solution {" in code_snippet and "public:" in code_snippet:
        return "cpp" 
    if "def " in code_snippet and ":" in code_snippet:
        return "python3"
    return "text"

def load_user_ranks(contest_slug):
    _, csv_file, _, _ = get_paths(contest_slug)
    ranks = {}
    if os.path.exists(csv_file):
        with open(csv_file, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                ranks[row["user"]] = row["rank"]
    return ranks

def load_user_slugs(contest_slug):
    output_dir, csv_file, _, _ = get_paths(contest_slug)
    slugs = {}
    if os.path.exists(csv_file):
        with open(csv_file, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                # Fallback to user if slug missing (for backward compatibility)
                slugs[row["user"]] = row.get("slug", row["user"])
    
    # Also check if raw_data.json exists (if csv not generated or missing users)
    raw_path = os.path.join(output_dir, "raw_data.json")
    if os.path.exists(raw_path):
        try:
            with open(raw_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                for entry in data.get("total_rank", []):
                    u = entry.get("username")
                    s = entry.get("user_slug") or u
                    if u and u not in slugs:
                        slugs[u] = s
        except Exception:
            pass

    # Also check cached user slugs mapping
    user_slugs_cache_file = os.path.join(output_dir, "user_slugs.json")
    if os.path.exists(user_slugs_cache_file):
        try:
            with open(user_slugs_cache_file, "r", encoding="utf-8") as f:
                cached_map = json.load(f)
                for u, s in cached_map.items():
                    if u not in slugs:
                        slugs[u] = s
        except Exception:
            pass
            
    return slugs

def load_user_submission_ids(contest_slug):
    _, csv_file, _, _ = get_paths(contest_slug)
    # Returns { user: { "Q1": sub_id, "Q2": sub_id... } }
    submissions = defaultdict(dict)
    if os.path.exists(csv_file):
        with open(csv_file, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            
            # Identify question ID columns (question1_id, question2_id...)
            q_cols = {} # { "question1_id": "Q1", ... }
            for fn in fieldnames:
                if fn.startswith("question") and fn.endswith("_id"):
                    try:
                        num = fn.replace("question", "").replace("_id", "")
                        q_cols[fn] = f"Q{num}"
                    except: pass
            
            for row in reader:
                user = row["user"]
                for col, q_label in q_cols.items():
                    sub_id = row.get(col)
                    if sub_id:
                        submissions[user][q_label] = sub_id
    return submissions

def export_submissions(contest_slug):
    print("[*] Exporting submissions from CSV...")
    _, csv_file, submissions_dir, _ = get_paths(contest_slug)
    
    if not os.path.exists(csv_file):
        print(f"!! CSV file not found: {csv_file}")
        return False
        
    if os.path.exists(submissions_dir):
        shutil.rmtree(submissions_dir)
    
    questions_languages = defaultdict(set)
    
    with open(csv_file, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        # Determine number of questions from header
        fieldnames = reader.fieldnames
        # Find max N where codeqN exists
        max_q = 0
        for f in fieldnames:
            if f.startswith("codeq"):
                try:
                    num = int(f.replace("codeq", ""))
                    max_q = max(max_q, num)
                except: pass
        
        print(f"[*] Detected {max_q} questions in CSV.")

        for row in reader:
            username = row["user"]
            for i in range(1, max_q + 1):
                q_col_name = f"question{i}_id"
                code_key = f"codeq{i}"
                
                sub_id = row.get(q_col_name)
                code = row.get(code_key)
                q_group = f"Q{i}"
                
                if sub_id and code and len(code.strip()) > 10:
                    lang = detect_language(code)
                    ext = "txt"
                    if lang == "java": ext = "java"
                    elif lang == "cpp": ext = "cpp"
                    elif lang == "python3": ext = "py"
                    
                    q_dir = os.path.join(submissions_dir, q_group, lang)
                    os.makedirs(q_dir, exist_ok=True)
                    
                    questions_languages[q_group].add(lang)
                    safe_username = username.encode('utf-8').hex()
                    file_path = os.path.join(q_dir, f"{safe_username}.{ext}")
                    with open(file_path, "w", encoding="utf-8") as out_f:
                        out_f.write(code)

    print(f"[✓] Export complete.")
    return questions_languages

def get_submission_code(contest_slug, question_id, username):
    _, _, submissions_dir, _ = get_paths(contest_slug)
    # Expected path: submissions_dir/Q#/lang/username.ext
    # We need to find the language and extension
    
    q_dir_base = os.path.join(submissions_dir, question_id)
    if os.path.exists(q_dir_base):
        # Search all language subdirectories
        for lang in os.listdir(q_dir_base):
            lang_dir = os.path.join(q_dir_base, lang)
            if not os.path.isdir(lang_dir): continue
            
            # Check for user file with any allowed extension
            # Common extensions based on export logic: .java, .cpp, .py, .txt
            possible_exts = ["java", "cpp", "py", "txt"]
            
            safe_username = username.encode('utf-8').hex()
            for ext in possible_exts:
                file_path = os.path.join(lang_dir, f"{safe_username}.{ext}")
                if os.path.exists(file_path):
                    try:
                        with open(file_path, "r", encoding="utf-8") as f:
                            return f.read()
                    except Exception as e:
                        print(f"Error reading file {file_path}: {e}")
                        return None

    # Fallback: read directly from submission_matrix.csv (works even before JPlag export)
    _, report_file, _, _ = get_paths(contest_slug)
    if os.path.exists(report_file) and question_id.startswith("Q") and question_id[1:].isdigit():
        q_num = question_id[1:]
        code_col = f"codeq{q_num}"
        try:
            with open(report_file, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get("user") == username or row.get("slug") == username:
                        code = row.get(code_col, "")
                        return code if code else None
        except Exception as e:
            print(f"Error reading submission_matrix.csv fallback: {e}")

    return None

_ai_cache = None

def get_contest_questions(contest_slug):
    """
    Returns the list of question objects for a contest.
    Tries raw_data.json first; if not found or empty, fetches from LeetCode contest info API
    and caches in contest_report_{contest_slug}/questions.json.
    """
    output_dir, _, _, _ = get_paths(contest_slug)
    os.makedirs(output_dir, exist_ok=True)
    
    # 1. Try raw_data.json
    raw_path = os.path.join(output_dir, "raw_data.json")
    if os.path.exists(raw_path):
        try:
            with open(raw_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                questions = data.get("questions", [])
                if questions:
                    return questions
        except Exception:
            pass

    # 2. Try questions.json cache
    q_cache_path = os.path.join(output_dir, "questions.json")
    if os.path.exists(q_cache_path):
        try:
            with open(q_cache_path, "r", encoding="utf-8") as f:
                questions = json.load(f)
                if questions:
                    return questions
        except Exception:
            pass

    # 3. Live fetch from contest info API (with retry and browser fallback)
    from curl_cffi import requests
    url = f"https://leetcode.com/contest/api/info/{contest_slug}/"
    headers = {"Accept-Encoding": "gzip, deflate"}
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=headers, impersonate="safari15_5", timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                questions = data.get("questions", [])
                if questions:
                    try:
                        with open(q_cache_path, "w", encoding="utf-8") as f:
                            json.dump(questions, f, indent=2)
                    except Exception:
                        pass
                    return questions
        except Exception as e:
            print(f"[!] Attempt {attempt + 1} fetching contest questions failed: {e}")
        import time
        time.sleep(0.5)

    # 4. Fallback: try chrome impersonation if safari failed
    try:
        resp = requests.get(url, headers=headers, impersonate="chrome120", timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            questions = data.get("questions", [])
            if questions:
                try:
                    with open(q_cache_path, "w", encoding="utf-8") as f:
                        json.dump(questions, f, indent=2)
                except Exception:
                    pass
                return questions
    except Exception as e:
        print(f"[!] Chrome fallback fetching contest questions failed: {e}")

    return []

def get_title_slug(contest_slug, question_id):
    """
    Finds the title_slug for a given question_id (e.g. Q3).
    question_id maps to index 0, 1, 2, 3 in the questions array.
    """
    try:
        q_idx = int(question_id.replace("Q", "")) - 1
        questions = get_contest_questions(contest_slug)
        if 0 <= q_idx < len(questions):
            return questions[q_idx].get("title_slug")
    except Exception:
        pass
    return None

def fetch_typing_replay(contest_slug, title_slug, username, user_slug=None):
    from curl_cffi import requests
    import json
    
    # Map username (which might be display name) to user_slug if not directly passed
    if not user_slug:
        slugs_map = load_user_slugs(contest_slug)
        user_slug = slugs_map.get(username, username)
    
    # --- Cache: check for cached replay events on disk ---
    output_dir, _, _, _ = get_paths(contest_slug)
    cache_dir = os.path.join(output_dir, "replays")
    os.makedirs(cache_dir, exist_ok=True)
    # Sanitize filename: replace slashes and special chars
    safe_user = user_slug.replace("/", "_").replace("\\", "_")
    safe_slug = title_slug.replace("/", "_").replace("\\", "_")
    cache_file = os.path.join(cache_dir, f"{safe_user}_{safe_slug}.json")
    
    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r") as f:
                cached = json.load(f)
                if cached:
                    return cached
        except Exception:
            pass
    
    # --- Live fetch from LeetCode API ---
    url = "https://leetcode.com/graphql/"
    fake_csrf = "fake_csrf_token_1234567890abcdef"
    headers = {
        "accept": "*/*",
        "content-type": "application/json",
        "referer": "https://leetcode.com/"
    }

    body = {
        "query": "\n    query UserContestReplayEvents($contestSlug: String!, $questionSlug: String!, $username: String) {\n  userContestReplayEvents(\n    contestSlug: $contestSlug\n    questionSlug: $questionSlug\n    username: $username\n  ) {\n    eventType\n    eventData\n    timestamp\n  }\n}\n    ",
        "variables": {
            "contestSlug": contest_slug,
            "questionSlug": title_slug,
            "username": user_slug
        },
        "operationName": "UserContestReplayEvents"
    }

    try:
        import time
        for attempt in range(3):
            response = requests.post(url, headers=headers, json=body, impersonate="safari15_5", timeout=10)
            if response.status_code == 200:
                data = response.json()
                d = data.get("data")
                if d:
                    events = d.get("userContestReplayEvents")
                    if events:
                        # Save to cache
                        try:
                            with open(cache_file, "w") as f:
                                json.dump(events, f)
                        except Exception:
                            pass
                        return events
                    else:
                        # User did not solve this question or has no replay recorded.
                        # Do NOT retry; cache empty list so future scans are instant.
                        try:
                            with open(cache_file, "w") as f:
                                json.dump([], f)
                        except Exception:
                            pass
                        return []
            else:
                print(f"Failed to fetch replay for {username} (status: {response.status_code}): {response.text[:200]}")
            # Retry only on network / server HTTP error
            if attempt < 2:
                time.sleep(1)
    except Exception as e:
        print(f"Error fetching typing replay for {username} (slug: {user_slug}): {e}")
    return []

def get_question_id(contest_slug, title_slug):
    """Returns the numeric question_id for a given title_slug."""
    questions = get_contest_questions(contest_slug)
    for q in questions:
        if q.get("title_slug") == title_slug:
            return str(q.get("question_id"))
    return None

def get_typing_replay_frames(contest_slug, title_slug, username, user_slug=None):
    events = fetch_typing_replay(contest_slug, title_slug, username, user_slug=user_slug)
    frames = []
    code_state = ""
    
    # Get the numeric questionId to filter events for this specific question
    target_qid = get_question_id(contest_slug, title_slug)
    import json
    
    # Pre-parse all events
    parsed_events = []
    for event in events:
        event_type = str(event.get("eventType"))
        event_data_str = event.get("eventData")
        timestamp = event.get("timestamp", 0)
        
        if not event_data_str:
            continue
        try:
            event_data = json.loads(event_data_str)
        except:
            continue
        parsed_events.append((event_type, event_data, timestamp))
    
    for i, (event_type, event_data, timestamp) in enumerate(parsed_events):
        event_qid = str(event_data.get("questionId", ""))
        
        # Filter by questionId
        if target_qid and event_qid and event_qid != target_qid:
            # Exception: switch_language events (types 0, 2) have the SOURCE question's ID.
            # Include them if the NEXT event belongs to our target question.
            if event_type in ("0", "2"):
                if i + 1 < len(parsed_events):
                    next_qid = str(parsed_events[i + 1][1].get("questionId", ""))
                    if next_qid == target_qid:
                        lang = event_data.get("lang", "unknown")
                        frames.append({"timestamp": timestamp, "code": code_state, "event": "switch_language", "lang": lang})
            continue
            
        if event_type == "7":
            if event_data.get("isFlush"):
                code_state = ""
            if "c" in event_data:
                code_state = event_data.get("c", "")
            else:
                changes = event_data.get("changes") or event_data.get("change", {}).get("changes", [])
                for change in changes:
                    from_pos = change.get("from", 0)
                    to_pos = change.get("to", from_pos)
                    insert_text = change.get("insert", "")
                    code_state = code_state[:from_pos] + insert_text + code_state[to_pos:]
                    
                    if len(insert_text) > 50 and not event_data.get("isFromInside", False):
                        has_comments = _check_paste_for_comments(insert_text)
                        frames.append({"timestamp": timestamp, "code": code_state, "event": "external_paste", "chars": len(insert_text), "text": insert_text, "has_comments": has_comments})
            frames.append({"timestamp": timestamp, "code": code_state, "event": "flush"})
            
        elif event_type == "10":
            if event_data.get("isFlush"):
                code_state = ""
            if "c" in event_data:
                old_changes = event_data["c"]
                if isinstance(old_changes, str):
                    code_state = old_changes
                elif isinstance(old_changes, list):
                    for change in old_changes:
                        if "t" in change:
                            insert_text = change["t"]
                            pos = change.get("l", len(code_state))
                            code_state = code_state[:pos] + insert_text + code_state[pos:]
                            
                            if len(insert_text) > 50:
                                has_comments = _check_paste_for_comments(insert_text)
                                frames.append({"timestamp": timestamp, "code": code_state, "event": "external_paste", "chars": len(insert_text), "text": insert_text, "has_comments": has_comments})
                        elif "l" in change and "d" in change:
                            pos = change["l"]
                            del_len = change["d"]
                            code_state = code_state[:pos] + code_state[pos + del_len:]
            else:
                changes = event_data.get("changes") or event_data.get("change", {}).get("changes", [])
                for change in changes:
                    from_pos = change.get("from", 0)
                    to_pos = change.get("to", from_pos)
                    insert_text = change.get("insert", "")
                    code_state = code_state[:from_pos] + insert_text + code_state[to_pos:]
                    
                    if len(insert_text) > 50 and not event_data.get("isFromInside", False):
                        has_comments = _check_paste_for_comments(insert_text)
                        frames.append({"timestamp": timestamp, "code": code_state, "event": "external_paste", "chars": len(insert_text), "text": insert_text, "has_comments": has_comments})
            
            frames.append({"timestamp": timestamp, "code": code_state, "event": "typing"})
            
        elif event_type in ("0", "2"):
            lang = event_data.get("lang", "unknown")
            frames.append({"timestamp": timestamp, "code": code_state, "event": "switch_language", "lang": lang})
            
        elif event_type == "4":
            status = event_data.get("result", {}).get("status", 0)
            frames.append({"timestamp": timestamp, "code": code_state, "event": "run_code", "status": status})
            
        elif event_type == "5":
            status = event_data.get("result", {}).get("status", 0)
            frames.append({"timestamp": timestamp, "code": code_state, "event": "submit_code", "status": status})
            
    return frames

def set_manual_override(contest_slug, username, is_ai):
    import json, os
    output_dir, _, _, _ = get_paths(contest_slug)
    override_path = os.path.join(output_dir, "manual_overrides.json")
    overrides = {}
    if os.path.exists(override_path):
        try:
            with open(override_path, "r") as f: overrides = json.load(f)
        except: pass
    if is_ai is None:
        if username in overrides:
            del overrides[username]
    else:
        overrides[username] = is_ai
    with open(override_path, "w") as f:
        json.dump(overrides, f)
        
    # Invalidate cache for this user
    global _ai_cache
    if _ai_cache is not None:
        keys_to_delete = [k for k in _ai_cache.keys() if k.startswith(f"{username}_")]
        for k in keys_to_delete:
            del _ai_cache[k]
        cache_path = os.path.join(output_dir, "ai_cache.json")
        try:
            with open(cache_path, "w") as f: json.dump(_ai_cache, f)
        except: pass

def get_manual_overrides(contest_slug):
    import json, os
    output_dir, _, _, _ = get_paths(contest_slug)
    override_path = os.path.join(output_dir, "manual_overrides.json")
    if os.path.exists(override_path):
        try:
            with open(override_path, "r") as f:
                return json.load(f)
        except: pass
    return {}

# --- TOP 500 AI SUSPECT SCANNER ---

def fetch_ranking_users_range(contest_slug, start_rank=1, end_rank=500):
    """
    Directly fetches users in the given rank range from LeetCode contest ranking API without
    requiring the full submission fetch pipeline.
    """
    from curl_cffi import requests
    import math
    from concurrent.futures import ThreadPoolExecutor, as_completed

    output_dir, _, _, _ = get_paths(contest_slug)
    os.makedirs(output_dir, exist_ok=True)

    # Each page has 25 users. LeetCode ranking API pages are 1-indexed.
    # Rank 1 is on page 1 (index 0). Rank 5001 is on page 201 (index 5000).
    start_page = max(1, math.floor((start_rank - 1) / 25) + 1)
    end_page = max(start_page, math.ceil(end_rank / 25))
    pages_to_fetch = list(range(start_page, end_page + 1))

    page_results = {}
    headers = {"Accept-Encoding": "gzip, deflate"}

    def fetch_page(page_num):
        url = f"https://leetcode.com/contest/api/ranking/{contest_slug}/?pagination={page_num}&region=global"
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=headers, impersonate="safari15_5", timeout=12)
                if resp.status_code == 200:
                    data = resp.json()
                    return page_num, data.get("total_rank", [])
            except Exception as e:
                pass
            import time
            time.sleep(0.5)
        return page_num, []

    # Fetch pages concurrently
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(fetch_page, p) for p in pages_to_fetch]
        for f in as_completed(futures):
            p_num, ranks = f.result()
            page_results[p_num] = ranks

    # Aggregate in page order
    all_ranks = []
    for p in pages_to_fetch:
        all_ranks.extend(page_results.get(p, []))

    # Save user slugs to user_slugs.json cache
    slugs_cache_file = os.path.join(output_dir, "user_slugs.json")
    slug_map = {}
    if os.path.exists(slugs_cache_file):
        try:
            with open(slugs_cache_file, "r", encoding="utf-8") as f:
                slug_map = json.load(f)
        except Exception:
            pass

    users = []
    for rank_entry in all_ranks:
        if rank_entry.get("data_region") == "CN":
            continue
        uname = rank_entry.get("username")
        uslug = rank_entry.get("user_slug") or uname
        raw_rank = rank_entry.get("rank")
        human_rank = (raw_rank + 1) if raw_rank is not None else 99999
        
        # Filter strictly within the requested [start_rank, end_rank]
        if uname and (start_rank <= human_rank <= end_rank):
            slug_map[uname] = uslug
            users.append({
                "username": uname,
                "user_slug": uslug,
                "rank": human_rank,
                "submissions": rank_entry.get("submissions") or {}
            })

    try:
        with open(slugs_cache_file, "w", encoding="utf-8") as f:
            json.dump(slug_map, f, indent=2)
    except Exception:
        pass

    users.sort(key=lambda u: u["rank"])
    return users

def get_top_users_range(contest_slug, start_rank=1, end_rank=500):
    """
    Returns users within the given rank range.
    Uses raw_data.json if it contains the full requested range;
    otherwise, directly queries LeetCode's ranking API on-demand.
    """
    import json
    output_dir, _, _, _ = get_paths(contest_slug)
    raw_json_file = os.path.join(output_dir, "raw_data.json")
    
    if os.path.exists(raw_json_file):
        try:
            with open(raw_json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            total_rank = data.get("total_rank", [])
            submissions_list = data.get("submissions", [])
            if total_rank:
                users = []
                for i, rank_entry in enumerate(total_rank):
                    is_cn = rank_entry.get("data_region") == "CN"
                    if not is_cn and i < len(submissions_list):
                        for q_val in submissions_list[i].values():
                            if isinstance(q_val, dict) and q_val.get("data_region") == "CN":
                                is_cn = True
                                break
                    if is_cn:
                        continue
                    
                    uname = rank_entry.get("username")
                    raw_rank = rank_entry.get("rank")
                    human_rank = (raw_rank + 1) if raw_rank is not None else (i + 1)
                    
                    if uname and (start_rank <= human_rank <= end_rank):
                        users.append({
                            "username": uname,
                            "user_slug": rank_entry.get("user_slug") or uname,
                            "rank": human_rank,
                            "submissions": rank_entry.get("submissions") or {}
                        })
                
                users.sort(key=lambda u: u["rank"])
                expected_count = end_rank - start_rank + 1
                # If raw_data has all or nearly all of the requested range, use it
                if len(users) >= min(expected_count, len(total_rank)):
                    return users
        except Exception:
            pass

    # If raw_data.json doesn't exist or doesn't cover this rank range, fetch directly from ranking API
    return fetch_ranking_users_range(contest_slug, start_rank=start_rank, end_rank=end_rank)

def analyze_replay_for_ai(contest_slug, username, title_slug, user_slug=None):
    """Analyzes a single user's typing replay for AI indicators in their pasted code."""
    import json
    
    events = fetch_typing_replay(contest_slug, title_slug, username, user_slug=user_slug) or []
    
    if not events:
        return {"ai_score": 0, "reasons": [], "paste_events": [], "paste_ratio": 0, "final_code": ""}
    
    # Process events to extract paste content
    paste_events = []
    code_state = ""
    total_typed_chars = 0
    total_pasted_chars = 0
    
    for event in events:
        event_type = str(event.get("eventType"))
        event_data_str = event.get("eventData")
        timestamp = event.get("timestamp", 0)
        
        if not event_data_str:
            continue
        try:
            event_data = json.loads(event_data_str)
        except:
            continue
        
        if event_type in ("7", "10"):
            if event_data.get("isFlush"):
                code_state = ""
            if event_type == "7" and "c" in event_data:
                code_state = event_data.get("c", "")
            else:
                changes = event_data.get("changes") or event_data.get("change", {}).get("changes", [])
                for change in changes:
                    from_pos = change.get("from", 0)
                    to_pos = change.get("to", from_pos)
                    insert_text = change.get("insert", "")
                    code_state = code_state[:from_pos] + insert_text + code_state[to_pos:]
                    
                    is_from_inside = event_data.get("isFromInside", False)
                    
                    if len(insert_text) > 50 and not is_from_inside:
                        total_pasted_chars += len(insert_text)
                        
                        # Analyze the pasted text for AI markers
                        has_comments = _check_paste_for_comments(insert_text)
                        has_ai_phrases = _check_paste_for_ai_phrases(insert_text)
                        
                        paste_events.append({
                            "timestamp": timestamp,
                            "chars": len(insert_text),
                            "has_comments": has_comments,
                            "has_ai_phrases": has_ai_phrases,
                            "preview": insert_text[:150]
                        })
                    else:
                        total_typed_chars += len(insert_text)
                
                # Handle old format
                if event_type == "10" and "c" in event_data and isinstance(event_data["c"], list):
                    for change in event_data["c"]:
                        if "t" in change:
                            insert_text = change["t"]
                            if len(insert_text) > 50:
                                total_pasted_chars += len(insert_text)
                                paste_events.append({
                                    "timestamp": timestamp,
                                    "chars": len(insert_text),
                                    "has_comments": _check_paste_for_comments(insert_text),
                                    "has_ai_phrases": _check_paste_for_ai_phrases(insert_text),
                                    "preview": insert_text[:150]
                                })
    
    final_code = code_state
    final_code_len = len(final_code) if final_code else 1
    paste_ratio = total_pasted_chars / final_code_len if final_code_len > 0 else 0
    
    # Score computation
    score = 0
    reasons = []
    
    # 1. Any paste with comments = strong AI indicator
    pastes_with_comments = [p for p in paste_events if p["has_comments"]]
    if pastes_with_comments:
        score += 40
        reasons.append(f"Comments detected in {len(pastes_with_comments)} pasted block(s)")
    
    # 2. AI phrases in pasted text
    pastes_with_ai_phrases = [p for p in paste_events if p["has_ai_phrases"]]
    if pastes_with_ai_phrases:
        score += 30
        reasons.append(f"AI-like phrases found in pasted code")
    
    # 3. High paste ratio
    if paste_ratio > 0.8:
        score += 25
        reasons.append(f"Paste ratio: {int(paste_ratio * 100)}% of code was pasted")
    elif paste_ratio > 0.5:
        score += 15
        reasons.append(f"Paste ratio: {int(paste_ratio * 100)}% of code was pasted")
    
    # 4. Very large single paste (> 300 chars)
    max_paste = max((p["chars"] for p in paste_events), default=0)
    if max_paste > 300:
        score += 20
        reasons.append(f"Large single paste of {max_paste} characters")
    
    # 5. Extremely fast completion (entire code pasted in < 30 seconds of editing)
    if len(events) > 0 and len(events) < 10 and paste_ratio > 0.9:
        score += 15
        reasons.append("Extremely few keystrokes — code appears fully pasted")
    
    return {
        "ai_score": min(score, 100),
        "reasons": reasons,
        "paste_events": paste_events,
        "paste_ratio": round(paste_ratio, 2),
        "final_code": final_code
    }

def _check_paste_for_comments(text):
    """Check if pasted text contains explanatory comments (AI signature)."""
    lines = text.split("\n")
    comment_count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("#"):
            # Exclude simple commented-out code
            if not re.search(r'(//|#)\s*[a-zA-Z_]\w*\s*(<<|>>|=|;|\()', stripped):
                comment_count += 1
    
    # Step-by-step pattern
    step_pattern = re.compile(r'(//|#)\s*(\d+\.|Step\s*\d+:?)', re.IGNORECASE)
    has_steps = any(step_pattern.search(line) for line in lines)
    
    return comment_count >= 2 or has_steps

def _check_paste_for_ai_phrases(text):
    """Check if pasted text contains phrases commonly found in AI-generated code."""
    ai_phrases = [
        "time complexity", "space complexity", "explanation:",
        "approach:", "algorithm:", "intuition:", "helper to",
        "function to", "base case", "edge case", "step 1",
        "step 2", "step 3", "// note:", "# note:"
    ]
    text_lower = text.lower()
    return any(phrase in text_lower for phrase in ai_phrases)

def _scan_user_worker(user, contest_slug, questions):
    username = user["username"]
    user_submissions = user.get("submissions") or {}
    
    # Fetch rating during scan
    user_rating = "N/A"
    attended_count = 0
    try:
        import rating_fetcher
        stats = rating_fetcher.get_rating(user["user_slug"])
        if stats:
            if "rating" in stats:
                user_rating = stats["rating"]
            if "attended" in stats:
                attended_count = stats["attended"]
    except Exception as e:
        print(f"[!] Error fetching rating for {user['user_slug']} in scan: {e}")

    user_result = {
        "username": username,
        "user_slug": user["user_slug"],
        "rank": user["rank"],
        "rating": user_rating,
        "attended": attended_count,
        "questions": {},
        "total_ai_score": 0,
        "total_reasons": []
    }
    
    max_score = 0
    all_reasons = []
    
    for q_id, q_info in questions.items():
        title_slug = q_info["title_slug"]
        numeric_qid = q_info.get("numeric_qid")

        # Optimization: If the ranking provided submissions dict and this question was not solved,
        # skip GraphQL query entirely!
        if user_submissions and numeric_qid and numeric_qid not in user_submissions:
            user_result["questions"][q_id] = {
                "ai_score": 0, "reasons": ["Unsolved"], 
                "paste_events": [], "paste_ratio": 0, "final_code": ""
            }
            continue

        try:
            analysis = analyze_replay_for_ai(contest_slug, username, title_slug, user_slug=user["user_slug"])
            user_result["questions"][q_id] = {
                "ai_score": analysis["ai_score"],
                "reasons": analysis["reasons"],
                "paste_events": analysis["paste_events"],
                "paste_ratio": analysis["paste_ratio"],
                "final_code": analysis["final_code"]
            }
            
            if analysis["ai_score"] > max_score:
                max_score = analysis["ai_score"]
            all_reasons.extend(analysis["reasons"])
            
        except Exception as e:
            print(f"[!] Error scanning {username} for {q_id}: {e}")
            user_result["questions"][q_id] = {
                "ai_score": 0, "reasons": ["Scan error"], 
                "paste_events": [], "paste_ratio": 0, "final_code": ""
            }
        
    user_result["total_ai_score"] = max_score
    user_result["total_reasons"] = list(set(all_reasons))
    
    return user_result

def run_top500_scan(contest_slug, n=500, start_rank=1, progress_callback=None, questions_to_scan=None):
    """Orchestrates scanning the top N users' replays for AI indicators using multithreading."""
    import json
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    output_dir, _, _, _ = get_paths(contest_slug)
    results_path = os.path.join(output_dir, "top500_ai_results.json")
    
    # Get top N users within range
    users = get_top_users_range(contest_slug, start_rank=start_rank, end_rank=n)
    if not users:
        return {"error": f"No users found for ranks {start_rank} to {n}. Please verify contest slug."}
    
    if questions_to_scan is None:
        questions_to_scan = ["Q3", "Q4"]

    # Build question slugs and numeric question_id mappings
    contest_questions = get_contest_questions(contest_slug)
    questions = {}
    for q_id in questions_to_scan:
        try:
            q_idx = int(q_id.replace("Q", "")) - 1
            if 0 <= q_idx < len(contest_questions):
                q_obj = contest_questions[q_idx]
                slug = q_obj.get("title_slug")
                if slug:
                    questions[q_id] = {
                        "title_slug": slug,
                        "numeric_qid": str(q_obj.get("question_id"))
                    }
        except Exception:
            pass
    
    if not questions:
        return {"error": f"Could not determine question slugs for contest {contest_slug}."}
    
    total_users = len(users)
    completed = 0
    results = []
    
    print(f"[*] Starting Top 500 AI scan: {total_users} users × {len(questions)} questions")
    
    # We use 10 threads as it proved to be a safe limit to avoid 429 errors from LeetCode
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(_scan_user_worker, user, contest_slug, questions): user for user in users}
        
        for future in as_completed(futures):
            try:
                user_result = future.result()
                results.append(user_result)
            except Exception as e:
                print(f"[!] Worker error during scan: {e}")
            
            completed += 1
            if progress_callback:
                progress_callback(int((completed / total_users) * 100))
    
    # Sort by AI score descending
    results.sort(key=lambda r: r["total_ai_score"], reverse=True)
    
    # Save ratings cache to disk once at the end of the batch scan
    try:
        import rating_fetcher
        rating_fetcher.save_cache()
    except Exception as e:
        print(f"[!] Warning saving rating cache after scan: {e}")

    # Save results
    output = {
        "contest_slug": contest_slug,
        "total_scanned": len(users),
        "total_flagged": len([r for r in results if r["total_ai_score"] >= 60]),
        "questions_scanned": list(questions.keys()),
        "suspects": results
    }
    
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    
    print(f"[✓] Top 500 scan complete. {output['total_flagged']} suspects flagged.")
    return output

def load_top500_results(contest_slug):
    """Load previously saved top 500 scan results."""
    import json
    output_dir, _, _, _ = get_paths(contest_slug)
    results_path = os.path.join(output_dir, "top500_ai_results.json")
    
    if not os.path.exists(results_path):
        return None
    
    try:
        with open(results_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

# --- CONTEST KEYWORD CHEATING DETECTOR ---

def get_contest_keywords(contest_slug):
    """Retrieves saved contest keywords (e.g. 2-4 secret words) from resources/contest_report_{slug}/keywords.json."""
    import json
    output_dir, _, _, _ = get_paths(contest_slug)
    kw_file = os.path.join(output_dir, "keywords.json")
    if os.path.exists(kw_file):
        try:
            with open(kw_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_contest_keywords(contest_slug, keywords):
    """Saves contest-specific keywords (array of strings) to resources/contest_report_{slug}/keywords.json."""
    import json
    output_dir, _, _, _ = get_paths(contest_slug)
    os.makedirs(output_dir, exist_ok=True)
    kw_file = os.path.join(output_dir, "keywords.json")
    
    clean_kws = list(dict.fromkeys([kw.strip() for kw in keywords if kw and kw.strip()]))
    with open(kw_file, "w", encoding="utf-8") as f:
        json.dump(clean_kws, f, indent=2)
    return clean_kws

def scan_replay_for_keywords(contest_slug, username, title_slug, keywords):
    """
    Scans a single user's typing replay events for occurrences of specified keywords or regex patterns.
    Returns dict: { matches: [...], matched_keywords: [...], is_flagged: bool }
    """
    import json, re
    if not keywords:
        return {"matches": [], "matched_keywords": [], "is_flagged": False}

    events = fetch_typing_replay(contest_slug, title_slug, username) or []
    if not events:
        return {"matches": [], "matched_keywords": [], "is_flagged": False}

    raw_str = json.dumps(events)

    # Compile regex patterns for keywords
    patterns = []
    for kw in keywords:
        kw_str = str(kw).strip()
        if not kw_str:
            continue
        try:
            patterns.append((kw_str, re.compile(kw_str, re.IGNORECASE)))
        except Exception:
            patterns.append((kw_str, re.compile(re.escape(kw_str), re.IGNORECASE)))

    if not patterns:
        return {"matches": [], "matched_keywords": [], "is_flagged": False}

    matches = []
    found_keywords = set()

    for event in events:
        event_type = str(event.get("eventType", ""))
        event_data_str = str(event.get("eventData", ""))
        timestamp = event.get("timestamp", 0)

        for kw, pat in patterns:
            m = pat.search(event_data_str)
            if m:
                found_keywords.add(kw)
                start = max(0, m.start() - 35)
                end = min(len(event_data_str), m.end() + 55)
                snippet = event_data_str[start:end].replace('\\n', ' ').replace('\n', ' ')

                label = "replay_match"
                if "insert" in event_data_str and len(event_data_str) > 100:
                    label = "pasted_text"
                elif event_type in ("7", "10"):
                    label = "code_edit"

                matches.append({
                    "keyword": kw,
                    "event_type": label,
                    "timestamp": timestamp,
                    "snippet": snippet
                })

    # Fallback to searching raw json string if per-event search didn't catch it
    if not matches:
        for kw, pat in patterns:
            m = pat.search(raw_str)
            if m:
                found_keywords.add(kw)
                start = max(0, m.start() - 35)
                end = min(len(raw_str), m.end() + 55)
                snippet = raw_str[start:end].replace('\\n', ' ').replace('\n', ' ')
                matches.append({
                    "keyword": kw,
                    "event_type": "raw_replay",
                    "timestamp": 0,
                    "snippet": snippet
                })

    # Deduplicate matches by keyword + snippet
    unique_matches = []
    seen = set()
    for m in matches:
        key = (m["keyword"], m["snippet"])
        if key not in seen:
            seen.add(key)
            unique_matches.append(m)

    return {
        "matches": unique_matches,
        "matched_keywords": list(found_keywords),
        "is_flagged": len(found_keywords) > 0
    }

def run_keyword_replay_scan(contest_slug, keywords=None, limit=500, questions_to_scan=None, progress_callback=None):
    """
    Scans replays for specified keywords/regex patterns across all cached replay files and Top N users.
    Auto-flags any user with a regex match as Cheating (score 100).
    Saves output to keyword_scan_results.json.
    """
    import json, time, re
    from concurrent.futures import ThreadPoolExecutor

    output_dir, _, _, _ = get_paths(contest_slug)
    results_path = os.path.join(output_dir, "keyword_scan_results.json")
    replays_dir = os.path.join(output_dir, "replays")

    if not keywords:
        keywords = get_contest_keywords(contest_slug)

    if not keywords:
        return {"error": "No keywords specified for this contest. Please add 2-4 keywords first."}

    # Save active keywords
    save_contest_keywords(contest_slug, keywords)

    # Compile regex patterns
    patterns = []
    for kw in keywords:
        kw_str = str(kw).strip()
        if not kw_str:
            continue
        try:
            patterns.append((kw_str, re.compile(kw_str, re.IGNORECASE)))
        except Exception:
            patterns.append((kw_str, re.compile(re.escape(kw_str), re.IGNORECASE)))

    if not patterns:
        return {"error": "No valid keywords or regex patterns provided."}

    # Build user info and question mapping (title_slug -> Q1/Q2/Q3/Q4)
    raw_path = os.path.join(output_dir, "raw_data.json")
    top500_path = os.path.join(output_dir, "top500_ai_results.json")
    q_map = {}
    user_map = {}

    # 1. First populate from top500_ai_results.json if available
    if os.path.exists(top500_path):
        try:
            with open(top500_path, "r", encoding="utf-8") as f:
                top_data = json.load(f)
            for s in top_data.get("suspects", []):
                u = s.get("username")
                us = s.get("user_slug") or u
                r = s.get("rank", 99999)
                info = {
                    "username": u,
                    "user_slug": us,
                    "rank": r
                }
                if u:
                    user_map[u] = info
                if us:
                    user_map[us] = info
        except Exception as e:
            print(f"[!] Warning reading top500_ai_results.json in keyword scan: {e}")

    # 2. Populate/supplement from raw_data.json
    if os.path.exists(raw_path):
        try:
            with open(raw_path, "r", encoding="utf-8") as f:
                raw_data = json.load(f)

            for i, q in enumerate(raw_data.get("questions", [])):
                slug = q.get("title_slug")
                if slug:
                    q_map[slug] = f"Q{i+1}"

            for rank_entry in raw_data.get("total_rank", []):
                u = rank_entry.get("username")
                us = rank_entry.get("user_slug") or u
                raw_rank = rank_entry.get("rank")
                human_rank = (raw_rank + 1) if raw_rank is not None else 99999
                info = {
                    "username": u,
                    "user_slug": us,
                    "rank": human_rank
                }
                if u:
                    user_map[u] = info
                if us:
                    user_map[us] = info
        except Exception as e:
            print(f"[!] Warning reading raw_data.json: {e}")

    # 3. Supplement user slugs from user_slugs.json cache if present
    slugs_cache_file = os.path.join(output_dir, "user_slugs.json")
    if os.path.exists(slugs_cache_file):
        try:
            with open(slugs_cache_file, "r", encoding="utf-8") as f:
                slug_dict = json.load(f)
            for uname, uslug in slug_dict.items():
                if uname in user_map and uslug not in user_map:
                    user_map[uslug] = user_map[uname]
                elif uslug in user_map and uname not in user_map:
                    user_map[uname] = user_map[uslug]
        except Exception:
            pass

    # 4. Fallback question mapping from questions.json if empty
    if not q_map:
        q_cache_path = os.path.join(output_dir, "questions.json")
        if os.path.exists(q_cache_path):
            try:
                with open(q_cache_path, "r", encoding="utf-8") as f:
                    q_list = json.load(f)
                for i, q in enumerate(q_list):
                    slug = q.get("title_slug")
                    if slug:
                        q_map[slug] = f"Q{i+1}"
            except Exception:
                pass

    # Fallback question mapping if empty
    if not q_map and questions_to_scan:
        for q_id in questions_to_scan:
            slug = get_title_slug(contest_slug, q_id)
            if slug:
                q_map[slug] = q_id

    print(f"[*] Starting Fast Regex Replay Scan for '{contest_slug}' with keywords: {keywords}")

    scanned_replays_count = 0
    replay_results = []

    if os.path.exists(replays_dir):
        files = [f for f in os.listdir(replays_dir) if f.endswith(".json")]
        scanned_replays_count = len(files)

        def process_replay_file(fname):
            fpath = os.path.join(replays_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            except Exception:
                return None

            matched_kws = set()
            matches_meta = []

            events = []
            try:
                events = json.loads(content)
            except Exception:
                pass

            for kw, pat in patterns:
                if events:
                    for evt in events:
                        evt_str = str(evt.get("eventData", ""))
                        m = pat.search(evt_str)
                        if m:
                            matched_kws.add(kw)
                            start = max(0, m.start() - 35)
                            end = min(len(evt_str), m.end() + 55)
                            matches_meta.append({
                                "keyword": kw,
                                "event_type": "replay_match",
                                "timestamp": evt.get("timestamp", 0),
                                "snippet": evt_str[start:end].replace('\\n', ' ').replace('\n', ' ')
                            })
                if kw not in matched_kws:
                    m = pat.search(content)
                    if m:
                        matched_kws.add(kw)
                        start = max(0, m.start() - 35)
                        end = min(len(content), m.end() + 55)
                        matches_meta.append({
                            "keyword": kw,
                            "event_type": "raw_replay",
                            "timestamp": 0,
                            "snippet": content[start:end].replace('\\n', ' ').replace('\n', ' ')
                        })

            if not matched_kws:
                return None

            base_name = fname[:-5]
            matched_user = base_name
            matched_qid = "Q1"

            for t_slug, q_id in q_map.items():
                safe_t_slug = t_slug.replace("/", "_").replace("\\", "_")
                if base_name.endswith("_" + safe_t_slug):
                    matched_user = base_name[:-len("_" + safe_t_slug)]
                    matched_qid = q_id
                    break

            return {
                "filename": fname,
                "user_part": matched_user,
                "q_id": matched_qid,
                "matched_keywords": list(matched_kws),
                "matches": matches_meta
            }

        with ThreadPoolExecutor(max_workers=16) as executor:
            batch_res = list(executor.map(process_replay_file, files))
        replay_results = [r for r in batch_res if r]

    # Group matches by user
    suspects_by_user = {}
    for r in replay_results:
        u_key = r["user_part"]
        u_info = user_map.get(u_key, {"username": u_key, "user_slug": u_key, "rank": 99999})
        uname = u_info["username"]

        if uname not in suspects_by_user:
            user_rating = "N/A"
            attended_count = 0
            try:
                import rating_fetcher
                stats = rating_fetcher.get_rating(u_info["user_slug"], cache_only=True)
                if stats:
                    if "rating" in stats: user_rating = stats["rating"]
                    if "attended" in stats: attended_count = stats["attended"]
            except Exception:
                pass

            suspects_by_user[uname] = {
                "username": uname,
                "user_slug": u_info["user_slug"],
                "rank": u_info["rank"],
                "rating": user_rating,
                "attended": attended_count,
                "matched_keywords": set(),
                "questions": {},
                "ai_score": 100,
                "is_cheater": True,
                "reasons": []
            }

        suspects_by_user[uname]["matched_keywords"].update(r["matched_keywords"])
        suspects_by_user[uname]["questions"][r["q_id"]] = {
            "matches": r["matches"],
            "matched_keywords": r["matched_keywords"]
        }

    # Format flagged suspects list & auto-flag in manual overrides
    flagged_suspects = []
    for uname, suspect_data in suspects_by_user.items():
        kws_list = list(suspect_data["matched_keywords"])
        suspect_data["matched_keywords"] = kws_list
        suspect_data["reasons"] = [f"Contest Keyword Match: {', '.join(kws_list)}"]

        # Auto-flag as Cheater in manual overrides!
        set_manual_override(contest_slug, uname, True)
        flagged_suspects.append(suspect_data)

    # Sort suspects by rank
    flagged_suspects.sort(key=lambda s: s["rank"])

    output = {
        "contest_slug": contest_slug,
        "keywords": keywords,
        "total_scanned": scanned_replays_count,
        "total_flagged": len(flagged_suspects),
        "questions_scanned": list(q_map.values()) if q_map else ["Q1", "Q2", "Q3", "Q4"],
        "suspects": flagged_suspects
    }

    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    if progress_callback:
        progress_callback(100)

    print(f"[✓] Regex Keyword Scan complete. {len(flagged_suspects)} cheaters flagged for keywords: {keywords}")
    return output

def load_keyword_results(contest_slug):
    """Loads cached keyword scan results and heals any missing ranks/ratings using top500_ai_results."""
    import json
    output_dir, _, _, _ = get_paths(contest_slug)
    results_path = os.path.join(output_dir, "keyword_scan_results.json")
    if not os.path.exists(results_path):
        return None
    try:
        with open(results_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        suspects = data.get("suspects", [])
        needs_rank_heal = any(s.get("rank") in (99999, "99999", None) for s in suspects)
        
        if needs_rank_heal:
            # Build lookup from top500_ai_results, raw_data, and user_slugs
            rank_map = {}
            top500_path = os.path.join(output_dir, "top500_ai_results.json")
            if os.path.exists(top500_path):
                try:
                    with open(top500_path, "r", encoding="utf-8") as tf:
                        top_data = json.load(tf)
                    for s in top_data.get("suspects", []):
                        u = s.get("username")
                        us = s.get("user_slug") or u
                        r = s.get("rank")
                        rating = s.get("rating")
                        attended = s.get("attended")
                        meta = {"rank": r, "rating": rating, "attended": attended, "user_slug": us}
                        if u and r not in (99999, None):
                            rank_map[u] = meta
                        if us and r not in (99999, None):
                            rank_map[us] = meta
                except Exception:
                    pass

            raw_path = os.path.join(output_dir, "raw_data.json")
            if os.path.exists(raw_path):
                try:
                    with open(raw_path, "r", encoding="utf-8") as rf:
                        raw_data = json.load(rf)
                    for rank_entry in raw_data.get("total_rank", []):
                        u = rank_entry.get("username")
                        us = rank_entry.get("user_slug") or u
                        raw_r = rank_entry.get("rank")
                        human_r = (raw_r + 1) if raw_r is not None else 99999
                        meta = {"rank": human_r, "user_slug": us}
                        if u and u not in rank_map:
                            rank_map[u] = meta
                        if us and us not in rank_map:
                            rank_map[us] = meta
                except Exception:
                    pass

            slugs_path = os.path.join(output_dir, "user_slugs.json")
            if os.path.exists(slugs_path):
                try:
                    with open(slugs_path, "r", encoding="utf-8") as sf:
                        slug_dict = json.load(sf)
                    for uname, uslug in slug_dict.items():
                        if uname in rank_map and uslug not in rank_map:
                            rank_map[uslug] = rank_map[uname]
                        elif uslug in rank_map and uname not in rank_map:
                            rank_map[uname] = rank_map[uslug]
                except Exception:
                    pass

            healed = False
            for s in suspects:
                if s.get("rank") in (99999, "99999", None):
                    u = s.get("username")
                    us = s.get("user_slug") or u
                    match_meta = rank_map.get(u) or rank_map.get(us)
                    if match_meta and match_meta.get("rank") not in (99999, None):
                        s["rank"] = match_meta["rank"]
                        if match_meta.get("user_slug"):
                            s["user_slug"] = match_meta["user_slug"]
                        if (not s.get("rating") or s.get("rating") == "N/A") and match_meta.get("rating"):
                            s["rating"] = match_meta["rating"]
                        if not s.get("attended") and match_meta.get("attended"):
                            s["attended"] = match_meta["attended"]
                        healed = True

            if healed:
                suspects.sort(key=lambda s: s.get("rank", 99999))
                data["suspects"] = suspects
                try:
                    with open(results_path, "w", encoding="utf-8") as wf:
                        json.dump(data, wf, indent=2)
                except Exception:
                    pass

        return data
    except Exception:
        return None


def analyze_ai_likelihood(code, language="text", username=None, contest_slug=None, title_slug=None):
    """
    Returns a dict with score (0-100) and reasons.
    """
    global _ai_cache
    cache_key = None
    cache_path = None
    
    if username and contest_slug:
        import hashlib, json
        output_dir, _, _, _ = get_paths(contest_slug)
        
        # Check manual overrides first
        override_path = os.path.join(output_dir, "manual_overrides.json")
        if os.path.exists(override_path):
            try:
                with open(override_path, "r") as f:
                    overrides = json.load(f)
                    if username in overrides:
                        is_ai = overrides[username]
                        return {
                            "score": 100 if is_ai else 0,
                            "reasons": [f"Manual override: {'Flagged as AI' if is_ai else 'Verified Human'}"]
                        }
            except: pass

        cache_path = os.path.join(output_dir, "ai_cache.json")
        if _ai_cache is None:
            if os.path.exists(cache_path):
                try:
                    with open(cache_path, "r") as f: _ai_cache = json.load(f)
                except: _ai_cache = {}
            else:
                _ai_cache = {}
                
        code_hash = hashlib.md5(code.encode('utf-8')).hexdigest()
        cache_key = f"{username}_{code_hash}"
        if cache_key in _ai_cache:
            return _ai_cache[cache_key]

    import re
    score = 0
    reasons = []

    # Try Ollama First
    def evaluate_with_ollama(code_text):
        import urllib.request, urllib.error, json
        prompt = f"""You are an expert AI detection system for competitive programming.
Analyze the following LeetCode submission and determine if it was written by an AI (like ChatGPT) or a human.
Respond ONLY with a valid JSON object containing exactly two keys:
1. "score": an integer from 0 to 100 representing the likelihood it is AI generated.
2. "reasons": a list of string reasons explaining the score (keep them brief).

Code:
```
{code_text}
```
"""
        req = urllib.request.Request("http://localhost:11434/api/generate", data=json.dumps({
            "model": "qwen2.5-coder:1.5b",
            "prompt": prompt,
            "stream": False,
            "format": "json"
        }).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                result = json.loads(response.read().decode())
                response_text = result.get("response", "{}")
                return json.loads(response_text)
        except Exception:
            return None

    ollama_result = evaluate_with_ollama(code)
    if ollama_result and isinstance(ollama_result, dict) and "score" in ollama_result:
        score = int(ollama_result.get("score", 0))
        reasons = ollama_result.get("reasons", [])
        if not isinstance(reasons, list): reasons = [str(reasons)]
        reasons.insert(0, "[Local LLM Evaluation]")
    else:
        # Fallback to static heuristics if Ollama is down/unavailable
    
        # 0. Clean Boilerplate
        clean_code = code
        clean_code = re.sub(r'/\*\*.*?\*/', '', clean_code, flags=re.DOTALL) # Multi-line comments usually at top
        clean_code = re.sub(r'// Note: The returned array must be malloced.*', '', clean_code)
        
        code_lines = [line.strip() for line in clean_code.split('\n') if line.strip()]
        total_lines = len(code_lines)
        
        comments = []
        if language in ["cpp", "java", "c"]:
            comments = [l for l in code_lines if l.startswith("//") or " //" in l or l.startswith("/*")]
        elif language == "python3":
            comments = [l for l in code_lines if l.startswith("#") or " #" in l]
            
        # Filter out commented-out code (rough heuristic: if it contains a semicolon or standard operator at the end, it might be code)
        actual_comments = []
        for c in comments:
            # If it's a C++ comment with code like `// cout << x;`
            if re.search(r'//\s*[a-zA-Z_]\w*\s*(<<|>>|=|;|\()', c): continue
            if re.search(r'#\s*[a-zA-Z_]\w*\s*(=|\()', c): continue
            actual_comments.append(c)

        comment_lines = len(actual_comments)
        
        # 1. Step-by-Step Comment Detection (The "ChatGPT Signature")
        step_pattern = re.compile(r'(//|#)\s*(\d+\.|Step\s*\d+:?)', re.IGNORECASE)
        step_comments = [c for c in actual_comments if step_pattern.search(c)]
        
        if len(step_comments) >= 2: # At least 2 steps implies a sequence
            score += 45
            reasons.append("Step-by-step algorithmic breakdown in comments")
            
        # 2. Adjusted Comment Ratio
        if total_lines > 0:
            ratio = comment_lines / total_lines
            if ratio > 0.15:
                score += 30
                reasons.append(f"High comment ratio ({int(ratio*100)}%)")
            elif ratio > 0.08:
                score += 15
                reasons.append("Contains explanatory comments")

        # 3. Suspicious Phrases
        ai_phrases = [
            "time complexity", "space complexity", "explanation:",
            "generated by", "happy coding", "hope this helps",
            "approach:", "algorithm:", "intuition:", "helper to", "function to"
        ]
        
        found_phrases = [p for p in ai_phrases if p in clean_code.lower()]
        if found_phrases:
            score += 40
            reasons.append(f"AI-like phrases found: {', '.join(found_phrases[:2])}")

        # 4. Advanced Variable Naming
        # Extract variables, ignore short ones and standard keywords
        tokens = re.findall(r'\b[a-zA-Z_]\w*\b', clean_code)
        keywords = {"int", "long", "return", "if", "else", "for", "while", "class", "public", "void", "def", "self", "import"}
        vars = [t for t in tokens if t not in keywords and len(t) > 3]
        
        long_vars = [t for t in vars if len(t) >= 14 and re.search(r'[a-z][A-Z]', t)] # CamelCase and long
        if len(set(long_vars)) >= 2:
            score += 20
            reasons.append(f"Verbose CamelCase variables ({', '.join(list(set(long_vars))[:2])})")

    # 5. Typing Replay Paste Detection
    if username and contest_slug and title_slug:
        events = fetch_typing_replay(contest_slug, title_slug, username) or []
        max_paste_len = 0
        import json
        for e in events:
            if str(e.get("eventType")) in ["7", "10"]:
                try:
                    event_data = json.loads(e.get("eventData", "{}"))
                    # New format
                    changes = event_data.get("changes") or event_data.get("change", {}).get("changes", [])
                    for change in changes:
                        insert_text = change.get("insert", "")
                        if "class Solution" not in insert_text and "class " not in insert_text:
                            max_paste_len = max(max_paste_len, len(insert_text))
                    
                    # Old format
                    old_changes = event_data.get("c", [])
                    if isinstance(old_changes, list):
                        for change in old_changes:
                            if "t" in change:
                                insert_text = change["t"]
                                if "class Solution" not in insert_text and "class " not in insert_text:
                                    max_paste_len = max(max_paste_len, len(insert_text))
                except Exception:
                    pass
        
        if max_paste_len > 150:
            score += 50
            reasons.append(f"Massive code copy-paste detected via replay ({max_paste_len} chars pasted at once)")

    # 6. User Profile Anomaly Detection
    if username and contest_slug:
        import rating_fetcher
        
        ranks = load_user_ranks(contest_slug)
        try:
            current_rank = int(ranks.get(username, "999999"))
        except ValueError:
            current_rank = 999999
            
        stats = rating_fetcher.get_rating(username, cache_only=True)
        if stats:
            try:
                hist_rating = int(stats.get("rating", "0"))
                total_solved = int(stats.get("total_solved", 0))
                
                # Reduced weighting slightly
                if current_rank <= 500 and hist_rating < 1700 and total_solved < 100:
                    score += 45
                    reasons.append(f"Profile Anomaly: Top {current_rank} rank but {total_solved} solved & {hist_rating} rating")
                elif current_rank <= 1000 and hist_rating < 1600 and total_solved < 50:
                    score += 25
                    reasons.append(f"Profile Anomaly: Top {current_rank} rank but lacks experience ({total_solved} solved)")
            except Exception:
                pass

    result = {
        "score": min(score, 100),
        "reasons": reasons
    }
    
    if cache_key and cache_path:
        _ai_cache[cache_key] = result
        try:
            with open(cache_path, "w") as f: json.dump(_ai_cache, f)
        except: pass
        
    return result

def get_references_dir(contest_slug):
    output_dir, _, _, _ = get_paths(contest_slug)
    # resource/contest_report_slug/references
    return os.path.join(output_dir, "references")

def save_reference_code(contest_slug, question_id, language, code):
    ref_dir = get_references_dir(contest_slug)
    # e.g. references/Q1/cpp/_AI_REFERENCE_.cpp
    
    ext = "txt"
    if language == "java": ext = "java"
    elif language == "cpp": ext = "cpp"
    elif language == "python3": ext = "py"
    
    target_dir = os.path.join(ref_dir, question_id, language) # question_id is roughly "Q1" or "1" needs checks
    os.makedirs(target_dir, exist_ok=True)
    
    # We use a fixed username for the reference to easily identify it
    file_path = os.path.join(target_dir, f"_AI_REFERENCE_.{ext}")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(code)
        
    # Cloud sync folder
    output_dir, _, _, _ = get_paths(contest_slug)
    s3.upload_directory(output_dir)
    return True

def get_saved_references(contest_slug):
    ref_dir = get_references_dir(contest_slug)
    refs = []
    if not os.path.exists(ref_dir):
        return refs
        
    for q_folder in os.listdir(ref_dir):
        q_path = os.path.join(ref_dir, q_folder)
        if os.path.isdir(q_path):
            for lang in os.listdir(q_path):
                lang_path = os.path.join(q_path, lang)
                if os.path.isdir(lang_path):
                    for f in os.listdir(lang_path):
                        if "_AI_REFERENCE_" in f:
                            # Read code
                            with open(os.path.join(lang_path, f), "r") as code_f:
                                content = code_f.read()
                            refs.append({
                                "question_id": q_folder,
                                "language": lang,
                                "code": content
                            })
    return refs

def inject_references(contest_slug, submissions_dir):
    """
    Copies stored references into the active submissions directory so JPlag sees them.
    """
    print("[*] Injecting AI references...")
    ref_dir = get_references_dir(contest_slug)
    if not os.path.exists(ref_dir):
        return

    # Walk through references and copy to submissions_dir
    # references layout: references/Q1/cpp/_AI_REFERENCE_.cpp
    # submissions layout: submissions/Q1/cpp/username.cpp
    
    # We need to map reference Q-folders to submission Q-folders
    # Assuming user provides Q-folder correctly as "Q1", "Q2" etc via API
    
    copied_count = 0
    for root, dirs, files in os.walk(ref_dir):
        for file in files:
            if "_AI_REFERENCE_" in file:
                src_path = os.path.join(root, file)
                
                # Determine relative path from ref_dir
                rel_path = os.path.relpath(src_path, ref_dir)
                dest_path = os.path.join(submissions_dir, rel_path)
                
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                shutil.copy2(src_path, dest_path)
                copied_count += 1
                
    print(f"[*] Injected {copied_count} reference files.")

def run_jplag(contest_slug, questions_languages):
    print("[*] Running JPlag...")
    _, _, submissions_dir, jplag_results_dir = get_paths(contest_slug)
    
    for q_id, languages in questions_languages.items():
        for lang in languages:
            src_dir = os.path.join(submissions_dir, q_id, lang)
            result_dir = os.path.join(jplag_results_dir, q_id, lang)
            os.makedirs(result_dir, exist_ok=True)
            
            jplag_lang = "java17" 
            if lang == "cpp": jplag_lang = "c/c++"
            elif lang == "python3": jplag_lang = "python3"
            elif lang == "java": jplag_lang = "java17"
            
            if lang == "text": continue
            
            print(f"    Processing Q:{q_id} Lang:{lang}...")

            cmd = [
                "java", "-jar", JPLAG_JAR,
                "-l", jplag_lang,
                "-r", result_dir,
                "-s", src_dir,
                "-m", "10"
            ]
            
            subprocess.run(cmd, capture_output=True, text=True)

def parse_and_cluster(contest_slug, threshold=50.0):
    print(f"[*] Parsing results with threshold {threshold}%...")
    _, _, _, jplag_results_dir = get_paths(contest_slug)
    
    # Dictionary to hold UF for each question: { "Q1": UnionFind(), "Q2": UnionFind()... }
    question_ufs = defaultdict(UnionFind)
    
    if not os.path.exists(jplag_results_dir):
        return question_ufs
        
    for q_id in os.listdir(jplag_results_dir):
        q_path = os.path.join(jplag_results_dir, q_id)
        if not os.path.isdir(q_path): continue
        
        # Ensure we have a UF for this question even if no matches found yet
        if q_id not in question_ufs:
            question_ufs[q_id] = UnionFind()
        
        for lang in os.listdir(q_path):
            lang_path = os.path.join(q_path, lang)
            if not os.path.isdir(lang_path): continue
            
            csv_path = os.path.join(lang_path, "matches_avg.csv")
            if os.path.exists(csv_path):
                with open(csv_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        try:
                            parts = line.strip().split(';')
                            if len(parts) < 4:
                                continue
                            
                            user1_file = parts[0]
                            u1_safe = user1_file.rsplit('.', 1)[0]
                            try:
                                u1 = bytes.fromhex(u1_safe).decode('utf-8')
                            except Exception:
                                u1 = u1_safe
                            
                            idx = 1
                            while idx + 2 < len(parts):
                                user2_file = parts[idx+1]
                                score_str = parts[idx+2]
                                
                                if not user2_file or not score_str:
                                    idx += 3
                                    continue
                                    
                                try:
                                    score = float(score_str)
                                    u2_safe = user2_file.rsplit('.', 1)[0]
                                    try:
                                        u2 = bytes.fromhex(u2_safe).decode('utf-8')
                                    except Exception:
                                        u2 = u2_safe
                                    
                                    if score >= threshold:
                                        # Union in the specific question's UF
                                        question_ufs[q_id].union(u1, u2)
                                except ValueError:
                                    pass
                                    
                                idx += 3
                        except Exception:
                            continue

    return question_ufs

def generate_plagiarism_report(contest_slug, question_ufs):
    print("[*] Generating Plagiarism Report...")
    output_dir, _, _, _ = get_paths(contest_slug)
    
    report_path = os.path.join(output_dir, "plagiarism_report.csv")
    with open(report_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["question", "cluster_id", "users_count", "users"])
        
        total_clusters = 0
        for q_id, uf in question_ufs.items():
            clusters = uf.get_clusters()
            for i, (root, members) in enumerate(clusters.items()):
                if len(members) > 1:
                    writer.writerow([q_id, i+1, len(members), ", ".join(members)])
                    total_clusters += 1
                
    print(f"[✓] Report saved to: {report_path}")
    print(f"    Found {total_clusters} clusters of potential plagiarism across all questions.")

def run_pipeline(contest_slug):
    if not setup_jplag():
        return False

    questions_languages = export_submissions(contest_slug)
    if questions_languages:
        # Inject references! (Assuming questions_languages structure is updated or we just copy blindly)
        # We need to explicitly make sure the pipeline knows about the languages if they were ONLY in references
        # But for now, we assume references strictly match languages present in the contest or JPlag will just skip/process them
        _, _, submissions_dir, _ = get_paths(contest_slug)
        inject_references(contest_slug, submissions_dir)
        
        run_jplag(contest_slug, questions_languages)
        
    question_ufs = parse_and_cluster(contest_slug, 50.0)
    generate_plagiarism_report(contest_slug, question_ufs)
    
    # Cloud sync folder
    output_dir, _, _, _ = get_paths(contest_slug)
    s3.upload_directory(output_dir)
    
    return True

if __name__ == "__main__":
    run_pipeline("biweekly-contest-172")
