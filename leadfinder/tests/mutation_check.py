"""Mutation check: break each fix on purpose; the unit tests must fail every time.

Not part of the normal test run (the file name does not start with "test_"). Run it by hand from the repository
root after changing leadfinder.py or the tests:

    python leadfinder/tests/mutation_check.py

It edits leadfinder/leadfinder.py in place for each mutant and always restores the original bytes. The suite
runs in this process with fresh imports per mutant, so no child processes are started and nothing touches the
network (every test uses canned responses or a local socket). Exit code 0 means every mutant was caught.
"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TARGET = TESTS.parent / "leadfinder.py"
NL = "\n"

# name: (text in leadfinder.py, replacement that breaks the behaviour a test should protect)
MUTANTS: dict[str, tuple[str, str]] = {
    "service signal never set": ('item["service_match"] = bool(', 'item["service_match"] = True or bool('),
    "self-promotion signal never set": ('item["looks_like_self_promotion"] = bool(', 'item["looks_like_self_promotion"] = False and bool('),
    "unpaid signal never set": ('item["mentions_unpaid_terms"] = bool(', 'item["mentions_unpaid_terms"] = False and bool('),
    "avoid-topic signal never set": ('item["avoid_topic"] = bool(', 'item["avoid_topic"] = False and bool('),
    "tag matched anywhere in the title": ('cfg["_drop_re"] = re.compile(r"^\\s*(?:"', 'cfg["_drop_re"] = re.compile(r"(?:"'),
    "tag needs a word boundary": ('for p in keywords["drop"]) + ")", re.IGNORECASE)', 'for p in keywords["drop"]) + r")(?![a-z0-9])", re.IGNORECASE)'),
    "failed line not neutralised": ("    failed = [_safe(f) for f in failed]", "    failed = list(failed)"),
    "invalid score beats valid": ("return float(cast(float, v)) if valid_score(v) else", "return float(v) if isinstance(v, (int, float)) else"),
    "nested judged file crashes": ("        except (OSError, ValueError, RecursionError):" + NL + "            return [], []", "        except (OSError, ValueError):" + NL + "            return [], []"),
    "bracket tags no longer drop": ('    if cfg["_drop_re"].match(', '    if False and cfg["_drop_re"].match('),
    "service filter back as a drop": ('        return "for-hire or offer tag"' + NL,
                                      '        return "for-hire or offer tag"' + NL + '    if not cfg["_service_re"].search(item["title"] + item["text"]):' + NL + '        return "no service"' + NL),
    "slots ignore signals": ("        return (not i.get(\"service_match\", True), warnings, window(", "        return (False, 0, window("),
    "one broken part fails the source": ("        except SOURCE_ERRORS as exc:" + NL + "            errors.append((name, exc))", "        except KeyboardInterrupt as exc:" + NL + "            errors.append((name, exc))"),
    "all parts broken looks fine": ("    if errors and len(errors) == len(parts):", "    if False:"),
    "part errors hidden": ('    failed += [f"{name} part', '    _ = [f"{name} part'),
    "recursion not a source error": ("OverflowError, RecursionError,", "OverflowError,"),
    "damaged judged file crashes": ("        except (OSError, ValueError, RecursionError):" + NL + "            return [], []", "        except (OSError, RecursionError):" + NL + "            return [], []"),
    "judgments not compacted": ("                if old is None or score(j) > score(old):", "                if True:"),
    "first-pass notes lost": ("notes = list(dict.fromkeys(earlier_notes + args.note))", "notes = list(args.note)"),
    "clean_text reads everything": ('html.unescape((raw or "")[: limit * 10])', 'html.unescape(raw or "")'),
    "tag pattern runs past next tag": ('text = re.sub(r"<[^<>]*>", " ", text)', 'text = re.sub(r"<[^>]+>", " ", text)'),
    "second select forgets first": ("earlier, earlier_notes = state.judgments(args.run)", "earlier, earlier_notes = [], []"),
    "future run blocks": ("-FUTURE_SLACK_SECONDS <= now - started < stale_seconds", "now - started < stale_seconds"),
    "run id not announced": ('print(json.dumps({"run": run_id}), file=sys.stderr, flush=True)', "pass"),
    "status hides run": ('"run_in_progress": state.run_info(),', ""),
    "body read ignores cancel": ("            if cancelled.is_set():" + NL + '                raise TimeoutError("request abandoned after the time limit")' + NL + "            self._left(stop)", "            self._left(stop)"),
    "connect ignores cancel": ("                if cancelled.is_set():  # the caller gave up", "                if False:  # the caller gave up"),
    "shared worker name": ('name=f"leadfinder-http-{id(self)}"', 'name="leadfinder-http"'),
    "bug hidden as source error": ('            raise outcome["bug"]', '            raise ValueError("hidden")'),
    "abandoned sockets not shut down": ("                    sock.shutdown(socket.SHUT_RDWR)", "                    pass"),
    "abandoned sockets not closed": ("                    sock.close()" + NL + "            raise TimeoutError", "                    pass" + NL + "            raise TimeoutError"),
    "fx rates per currency unchecked": ("                                         or not math.isfinite(rate) or rate <= 0):", "                                         and False):"),
    "judged duplicates kept": ('or (jid in best and best[jid]["score"] >= value)', ""),
    "key-overlap dedupe removed": ('if used.isdisjoint(lead["keys"]):', "if True:"),
    "caller waits for worker forever": ("worker.join(max(0.0, stop - time.monotonic()))", "worker.join()"),
    "cut-short body accepted": ('if size <= self.max_bytes and getattr(resp, "length", None):', "if False:"),
    "ascii digit check removed": ("text.isascii() and text.isdigit()", "text.isdigit()"),
    "overflow not caught": ("except OverflowError:  # integers", "except ZeroDivisionError:  # integers"),
    "per-item isolation removed": ("            out.append(BAD_ITEM)" + NL + "            continue", "            raise"),
    "url validation removed": ('    if not valid_https_url(item.get("url")):', '    if not item.get("url"):'),
    "report not single-line": ('one_line = " ".join(text.split())', "one_line = text"),
    "windows lock never blocks": ("                if time.monotonic() >= give_up:" + NL + '                    raise BusyError(f"another',
                                  "                if True:" + NL + "                    break" + NL + "                if time.monotonic() >= give_up:" + NL + '                    raise BusyError(f"another'),
    "second run allowed": ("now - started < stale_seconds", "False"),
    "run id not checked": ('if not run_id or not current or current.get("run_id") != run_id:', "if False:"),
    "failed collect keeps run": ("                        state.end_run(run_id)" + NL + "                        raise", "                        raise"),
    "selection ignores run": ('or data.get("run") != run_id or', "or"),
    "text keys never expire early": ('text_cutoff if key.startswith("txt:") else cutoff', "cutoff"),
    "feed keeps scanning after missing bracket": ("            if body == NO_MORE_TAGS:" + NL + "                break",
                                                  "            if body == NO_MORE_TAGS:" + NL + "                pos = start + 1" + NL + "                continue"),
    "budget text crashes": ("        if isinstance(value, bool) or not isinstance(value, float) or not math.isfinite(value):" + NL + "            return str(value)[:20]", "        if False:" + NL + "            return str(value)[:20]"),
    "config numbers unchecked": ("    for dotted in REQUIRED_NUMBERS:" + NL + "        _number(cfg, dotted)", "    pass"),
    "score sum unchecked": ("    if top != SCORE_MAX:", "    if top != top:"),
    "fx rates unchecked": ('    if not isinstance(rates, dict) or "USD" not in rates:', "    if False:"),
    "feed item cap ignored": ("while len(out) < max_items and", "while"),
    "niche words not a service match": ('or bool(item["niches"])', 'or False'),
    "niches never tagged": ('item["niches"] = [n["key"] for n in cfg["_niches"] if n["_re"].search(blob)]', 'item["niches"] = []'),
    "bids not read": ('        item["bids"] = bid_count(p)', '        item["bids"] = None'),
    "bid count accepts anything": ("return count if type(count) is int and 0 <= count < 1_000_000 else None", "return count"),
    "busy never busy": ('else "busy" if bids >= c["busy_min_bids"] else "normal"', 'else "normal"'),
    "browser posts keep claimed bids": ('    item.setdefault("bids", None)', '    item.setdefault("bids", 0)'),
    "deep queries not searched": ('(rotation["deep_queries"] if rotation else [])', '[]'),
    "deep search every run": ('or state.rotation().get("date") == moment.date().isoformat():', ':'),
    "rotation hour ignored": ("or moment.hour < r[\"utc_hour_from\"]", ""),
    "rotation never saved": ('        state.save_rotation({"date": utc_day(now).isoformat(), "niche": niche["key"]})', '        pass'),
    "same niche every day": ("return niches[moment.date().toordinal() % len(niches)]", "return niches[0]"),
    "browser queries not handed over": ('"browser_queries": niche["browser_queries"]}', '"browser_queries": []}'),
    "competition ignored in ranking": ('bonus.get(str(i.get("competition")), 0)', '0'),
    "competition ignored in slots": ('COMPETITION_RANK.get(str(i.get("competition")), 1)', '1'),
    "today niche ignored in slots": ('in_niche = today is not None and today in (i.get("niches") or [])', 'in_niche = False'),
    "bids missing from report": ('f"{_bids(lead)}",', '"",'),
    "deep search not in report": ('    if isinstance(rotation, dict) and rotation.get("name"):', '    if False:'),
    "trends not in report": ("        lines += [_safe(str(t))[:200] for t in trends] + [\"\"]", "        pass"),
    "trend text not neutralised": ("[_safe(str(t))[:200] for t in trends]", "[str(t)[:200] for t in trends]"),
    "counts every run": ('        if niche and cfg["sources"].get("freelancer", {}).get("enabled"):', '        if cfg["sources"].get("freelancer", {}).get("enabled"):'),
    "counts ignore freelancer switch": ('        if niche and cfg["sources"].get("freelancer", {}).get("enabled"):', '        if niche:'),
    "counts ignore time limit": ("        if client.stop_at is not None and time.monotonic() >= client.stop_at:" + NL + "            continue  # the collect", "        if False:" + NL + "            continue  # the collect"),
    "failed count kills trends": ("        except SOURCE_ERRORS:" + NL + "            continue", "        except KeyboardInterrupt:" + NL + "            continue"),
    "change vs week before missing": ('parts.append(f"{count - earlier:+d} vs the {days} days before")', 'pass'),
    "least crowded missing": ('lines.append(f"Least crowded now: {name} (median {least:g} bids)")', 'pass'),
    "bid history unbounded": ('trends["bids"] = dict(newest[: int(t["max_bid_posts"])])', 'trends["bids"] = dict(newest)'),
    "bid history keeps old": ("if v[0] >= cutoff), key=", "if True), key="),
    "damaged trends crash": ("        except (OSError, ValueError, RecursionError):" + NL + "            return {}", "        except OSError:" + NL + "            return {}"),
    "niche config unchecked": ("    cfg[\"_niches\"] = load_niches(cfg)", "    cfg[\"_niches\"] = [{**n, \"_re\": whole_words(n[\"match\"])} for n in cfg[\"niches\"]]"),
    "rotation hour unchecked": ('if cfg["rotation"]["utc_hour_from"] > 23 or', 'if'),
    "old quiet posts beat fresh ones": ("warnings, window(i[\"age_hours\"]), not in_niche,", "warnings, 0, not in_niche,"),
    "collect ranks without windows": ('niche["key"] if niche else None, cfg["windows_hours"])', 'niche["key"] if niche else None)'),
    "failed deep search uses up the day": ('    if niche and report.get("freelancer", {}).get("status") in ("ok", "disabled"):', '    if niche:'),
    "trends without rotation allowed": ('    if trends["enabled"] and not cfg["rotation"]["enabled"]:', '    if False:'),
    "fractional trend days allowed": ('    if any(type(trends[k]) is not int for k in', '    if False and any(type(trends[k]) is not int for k in'),
    "collect time limit ignored": ("        if time.monotonic() >= client.stop_at:", "        if False:"),
    # free sources, nine skill areas and the LinkedIn/Facebook search plan (30 November, with review 1 fixes)
    "plan ignores whose turn it is": ("if i % int(b[\"runs_per_day\"]) == slot]", "if i % int(b[\"runs_per_day\"]) == 0]"),
    "plan drops general searches": ("    queries = list(b[\"general_queries\"])", "    queries = []"),
    "plan ignores the search cap": ("queries = list(dict.fromkeys(queries))[: int(b[\"searches_per_site\"])]", "queries = list(queries)[: int(b[\"searches_per_site\"])]"),
    "plan keeps duplicate queries": ("queries = list(dict.fromkeys(queries))[: int(b[\"searches_per_site\"])]", "queries = list(queries)"),
    "query not URL-encoded": ("enc = urllib.parse.quote(text, safe=\"\")", "enc = text"),
    "wide search uses the normal url": ("\"wide_url\": site[\"wide_url\"].replace(", "\"wide_url\": site[\"url\"].replace("),
    "run slot is the hour block, not the nearest": ("    return int((minutes + block / 2) // block) % runs", "    return int(minutes // block) % runs"),
    "run slot ignores the time": ("    return int((minutes + block / 2) // block) % runs", "    return 0"),
    "sites not alternated": ("    for q in queries:  # alternate the sites, so a run that is cut short has still covered every site" + NL + "        for site in b[\"social_sites\"]:",
                             "    for site in b[\"social_sites\"]:" + NL + "        for q in queries:"),
    "logged searches dropped": ("        log[(key[0], key[1], entry[\"wide\"])] = entry  # the latest count for a search wins", "        pass"),
    "invalid search entries accepted": ("            and isinstance(e.get(\"wide\"), bool))", "            or True)"),
    "unplanned searches stored": ("            unplanned += 1  # only searches from this run's plan are kept, so junk cannot push them out" + NL + "            continue",
                                  "            unplanned += 1" + NL + "            key = (entry[\"site\"], entry[\"query\"])"),
    "facebook gets the quotes": ("            text = q if site[\"exact_phrases\"] else plain_query(q)", "            text = q"),
    "linkedin loses the quotes": ("            text = q if site[\"exact_phrases\"] else plain_query(q)", "            text = plain_query(q)"),
    "exact_phrases not checked": (" or not isinstance(s.get(\"exact_phrases\"), bool)", ""),
    "report leaves out searches": ("    lines += searches or []", "    lines += []"),
    "browser settings not checked": ("    check_browser(cfg[\"browser\"], cfg[\"_niches\"])", "    pass"),
    "search capacity not checked": ("    if len(b[\"general_queries\"]) + busiest > b[\"searches_per_site\"]:", "    if False:"),
    "wide scroll may be shorter": ("    if b[\"wide_scroll_until_hours\"] < b[\"scroll_until_hours\"]:", "    if False:"),
    "pause order not checked": ("            and 0 <= value[0] <= value[1])", "            and 0 <= value[0])"),
    "url without query placeholder accepted": ("any(not isinstance(s.get(k), str) or \"{query}\" not in s[k] or not valid_https_url(s[k])", "any(not isinstance(s.get(k), str) or not valid_https_url(s[k])"),
    "posts read counted as searches": ("len(planned), sum(e[\"posts_seen\"] for e in mine)))", "len(planned), len(mine)))"),
    "searched dict not unpacked": ("        incoming = incoming.get(\"posts\", [] if \"searched\" in incoming else None)", "        pass"),
    "log without posts rejected": ("        incoming = incoming.get(\"posts\", [] if \"searched\" in incoming else None)", "        incoming = incoming.get(\"posts\")"),
    "damaged search log crashes add": ("    log = {(e[\"site\"], e[\"query\"], e[\"wide\"]): e for e in (earlier if isinstance(earlier, list) else [])",
                                       "    log = {(e[\"site\"], e[\"query\"], e[\"wide\"]): e for e in earlier"),
    "widening settings not in rules": ("            \"wide_scroll_until_hours\": cfg[\"browser\"][\"wide_scroll_until_hours\"],", ""),
    # posts shown without their own link: the poster's page plus the post's opening identifies them (30 November)
    "poster page used as a lead key": ("    if not item.get(\"poster_link\"):  # a poster's page", "    if True:  # a poster's page"),
    "poster posts keyed by the page alone": ("        if link == \"poster\":  # the same poster's other posts must stay separate leads",
                                             "        if False:"),
    "poster flag never set": ("            item[\"poster_link\"] = True", "            pass"),
    "link kind not checked": ("        if link not in LINK_KINDS:", "        if False:"),
    "poster id uses the title too": ("(poster_words(raw[\"text\"]) or poster_words(raw[\"title\"]))",
                                     "(poster_words(raw[\"title\"] + raw[\"text\"]))"),
    "poster id without the title fallback": ("(poster_words(raw[\"text\"]) or poster_words(raw[\"title\"]))",
                                             "(poster_words(raw[\"text\"]))"),
    "poster id keeps see more": ("re.sub(r\"[\\W_]+\", \" \", SEE_MORE_RE.sub(\"\", text).casefold())",
                                 "re.sub(r\"[\\W_]+\", \" \", text.casefold())"),
    "poster id drops non-latin letters": ("re.sub(r\"[\\W_]+\", \" \", SEE_MORE_RE", "re.sub(r\"[^a-z0-9]+\", \" \", SEE_MORE_RE"),
    "poster id keeps punctuation and case": ("    return \" \".join(re.sub(r\"[\\W_]+\", \" \", SEE_MORE_RE.sub(\"\", text).casefold()).split())",
                                             "    return \" \".join(SEE_MORE_RE.sub(\"\", text).split())"),
    "typographic quotes kept for facebook": ("QUOTE_MARKS = '\"\\u201c\\u201d\\u201e\\u00ab\\u00bb'", "QUOTE_MARKS = '\"'"),
    "single quotes matter when matching": ("[{QUOTE_MARKS}'\\u2018\\u2019]", "[{QUOTE_MARKS}]"),
    "empty phrase accepted": (" and all(p.strip() for p in phrases)", ""),
    "OR accepted": ("\\b(?:AND|OR|NOT)\\b", "\\b(?:AND|NOT)\\b"),
    "AND and NOT accepted": ("\\b(?:AND|OR|NOT)\\b", "\\b(?:OR)\\b"),
    "typographic quotes accepted in config": ("[\\u201c\\u201d\\u201e\\u00ab\\u00bb()]|", "[()]|"),
    "unpaired quotes accepted": ("query.count('\"') % 2 == 0 and ", ""),
    "query without words accepted": ("    return (bool(plain_query(query)) and ", "    return (True and "),
    "plain query keeps quotes": ("    return \" \".join(re.sub(f\"[{QUOTE_MARKS}]\", \" \", query).split())", "    return \" \".join(query.split())"),
    "case and spaces matter": ("    return \" \".join(re.sub(f\"[{QUOTE_MARKS}'\\u2018\\u2019]\", \" \", text).split()).casefold()", "    return text"),
    "quotes matter when matching searches": ("re.sub(f\"[{QUOTE_MARKS}'\\u2018\\u2019]\", \" \", text)", "text"),
    # a run must fit Nod's 30-minute turn limit (30 November, after live run 2)
    "deadline ignores the time budget": ("deadline = iso(now + float(b[\"time_budget_minutes\"]) * 60)", "deadline = iso(now + 30 * 60)"),
    "deadline missing from the plan": ("\"deadline\": deadline, \"searches\": searches}", "\"searches\": searches}"),
    "niche queries do not rotate": ("    start = utc_day(now).toordinal() % len(qs)", "    start = 0"),
    "niche query count ignored": ("    return (qs[start:] + qs[:start])[:count]", "    return qs[start:] + qs[:start]"),
    "time budget not limited": ("    if not 1 <= b[\"time_budget_minutes\"] <= MAX_BROWSER_MINUTES:", "    if not 1 <= b[\"time_budget_minutes\"]:"),
    "zero time budget accepted": ("    if not 1 <= b[\"time_budget_minutes\"] <= MAX_BROWSER_MINUTES:", "    if not 0 <= b[\"time_budget_minutes\"] <= MAX_BROWSER_MINUTES:"),
    "time budget not in rules": ("            \"browser_time_budget_minutes\": cfg[\"browser\"][\"time_budget_minutes\"],", ""),
    # judgments must name the post they were written for (30 November, after live run 3)
    "judged title not checked": ("        if given is not None and not same_title(given, by_id[jid][\"title\"]):", "        if False:"),
    "judgment without a title refused": ("        if given is not None and not same_title(", "        if not same_title("),
    "title check ignores the opening": ("    return poster_words(given)[: len(want)] == want", "    return bool(poster_words(given))"),
    "title check is exact text": ("    want = poster_words(actual)[:TITLE_CHECK_CHARS]\n    return poster_words(given)[: len(want)] == want",
                                  "    want = actual[:TITLE_CHECK_CHARS]\n    return given[: len(want)] == want"),
    "non-text title accepted": ("    if not isinstance(given, str):\n        return False", "    if not isinstance(given, str):\n        return True"),
    "mismatched ids not reported": ("\"title_mismatch_ids\": mismatched,", "\"title_mismatch_ids\": [],"),
    "per-site duplicates kept": ("            if (site[\"name\"], norm(text)) in planned:", "            if False:"),
    "report hides that the link is the poster's page": ("if lead.get(\"poster_link\") else \"   \")", "if False else \"   \")"),
    "browser budget never read": ("browser_budget(cfg, raw.get(\"budget\"))", "browser_budget(cfg, None)"),
    "pay per period never checked": ("        if b.get(\"type\") in PERIOD_TYPES and b.get(\"hours\") and usd /", "        if False and usd /"),
    "period pay checked without hours": ("in PERIOD_TYPES and b.get(\"hours\") and usd / b[\"hours\"] <", "in PERIOD_TYPES and usd / (b.get(\"hours\") or 160) <"),
    "weekly hours not scaled to the period": ("            hours = weekly * full[kind] / full[\"weekly\"]", "            hours = weekly"),
    "period fields read for fixed pay": ("    if kind in PERIOD_TYPES:\n        full = cfg", "    if True:\n        full = cfg"),
    "range bottom decides": ("\"max_usd\": budget_usd(cfg, high if high is not None else low, code)}", "\"max_usd\": budget_usd(cfg, low if low is not None else high, code)}"),
    "currency case kept": ("    code = currency.upper()", "    code = currency"),
    "type case kept": ("    kind = kind.strip().lower() if isinstance(kind, str) else None", "    kind = kind if isinstance(kind, str) else None"),
    "list type crashes": ("    kind = kind.strip().lower() if isinstance(kind, str) else None", "    kind = kind.strip().lower() if isinstance(kind, str) else kind"),
    "unknown budget type kept": ("    if kind not in BUDGET_UNITS:", "    if kind is None:"),
    "bad currency kept": ("not CURRENCY_CODE.fullmatch(currency):", "not CURRENCY_CODE.match(currency):"),
    "zero pay kept": ("        return 0 < value < MAX_AMOUNT\n    return math.isfinite(value) and 0 < value < MAX_AMOUNT", "        return 0 <= value < MAX_AMOUNT\n    return math.isfinite(value) and 0 <= value < MAX_AMOUNT"),
    "huge integer crashes": ("    if isinstance(value, int):\n        return 0 < value < MAX_AMOUNT\n", ""),
    "huge pay kept": ("MAX_AMOUNT = 1e12", "MAX_AMOUNT = float(\"inf\")"),
    "boolean pay kept": ("    if isinstance(value, bool) or not isinstance(value, (int, float)):\n        return False", "    if not isinstance(value, (int, float)):\n        return False"),
    "bad weekly hours kept": ("        if weekly is not None and not (_amount(weekly) and weekly <= HOURS_IN_WEEK):", "        if False:"),
    "more hours than a week kept": ("and weekly <= HOURS_IN_WEEK):", "):"),
    "non-boolean full_time kept": ("        if not isinstance(full_time, bool):", "        if False:"),
    "no-pay dict counts as unreadable": ("        return any(v not in (None, \"\", [], {}) for k, v in raw.items() if k not in BUDGET_DESCRIPTION_KEYS)", "        return True"),
    "misplaced amount counts as none": ("        return any(v not in (None, \"\", [], {}) for k, v in raw.items() if k not in BUDGET_DESCRIPTION_KEYS)", "        return raw.get(\"min\") is not None or raw.get(\"max\") is not None"),
    "amount-less budget kept": ("    if low is None and high is None:\n        return None, \"put the amount in min or max\"", "    if False:\n        return None, \"put the amount in min or max\""),
    "false or 0 counts as unreadable": ("    return bool(raw) and not isinstance(raw, bool)", "    return raw is not None"),
    "no-pay text counts as unreadable": ("        return any(ch.isdigit() for ch in raw)", "        return bool(raw)"),
    "reversed range kept": ("    if low is not None and high is not None and low > high:", "    if False:"),
    "non-object budget crashes": ("    if not isinstance(raw, dict):\n        return None, \"must be an object\"", "    if False:\n        return None, \"must be an object\""),
    "ignored budget not reported": ("note = f\"added (budget ignored: {budget_problem})\" if budget_problem else \"added\"", "note = \"added\""),
    "unreadable budget reported as not stated": ("pay = UNREADABLE_BUDGET if lead.get('budget_unreadable') else", "pay = UNREADABLE_BUDGET if False else"),
    "unreadable budget not marked": ("        if budget_problem:  # the post names pay", "        if False:  # the post names pay"),
    "report drops the period": ("    unit = BUDGET_UNITS.get(str(b.get(\"type\")), \"\")", "    unit = \"\""),
    "report uses exponent form": ("        return f\"{value:.0f}\" if float(value).is_integer() else", "        return f\"{value:g}\" if float(value).is_integer() else"),
    "report rounds cents away": ("else f\"{value:.2f}\".rstrip(\"0\").rstrip(\".\")", "else f\"{value:.0f}\""),
    "report overflows on a huge integer": ("not isinstance(value, float) or not math.isfinite(value):", "not isinstance(value, (int, float)) or not math.isfinite(value):"),
    "rates not given to the judge": ("            \"fx_to_usd\": {k: v for k, v in cfg[\"budget\"][\"fx_to_usd\"].items() if not k.startswith(\"_\")},\n", ""),
    "period hours not validated": ("    if (not isinstance(hours, dict) or {k for k in hours if not k.startswith(\"_\")} != set(PERIOD_TYPES)", "    if (not isinstance(hours, dict)"),
    "zero hours accepted": ("                   or hours[p] <= 0 for p in PERIOD_TYPES)):", "                   or hours[p] < 0 for p in PERIOD_TYPES)):"),
    # owner feedback, 1 December 2026: full-time roles, filled titles, outside-stack, staffing and filled signals
    "full-time title kept": ('if cfg["_full_time_re"].search(title) and not cfg["_full_time_exceptions_re"].search(title):', 'if False:'),
    "full-time exceptions lost": ('if cfg["_full_time_re"].search(title) and not cfg["_full_time_exceptions_re"].search(title):', 'if cfg["_full_time_re"].search(title):'),
    "filled title kept": ('    if cfg["_closed_title_re"].search(title):', '    if False:'),
    "closed title matched as whole words": ('cfg["_closed_title_re"] = re.compile("|".join(f"(?:{p})" for p in keywords["closed_title"]), re.IGNORECASE)', 'cfg["_closed_title_re"] = re.compile(r"\b(filled|closed|hired)\b", re.IGNORECASE)'),
    "full-time signal never set": ('item["mentions_full_time"] = bool(', 'item["mentions_full_time"] = False and bool('),
    "outside-stack signal never set": ('item["outside_stack"] = bool(', 'item["outside_stack"] = False and bool('),
    "staffing signal never set": ('item["staffing_contract"] = bool(', 'item["staffing_contract"] = False and bool('),
    "filled signal never set": ('item["marked_filled"] = bool(', 'item["marked_filled"] = False and bool('),
    "new signals do not rank down": ('WARNING_SIGNALS = SIGNALS[1:]', 'WARNING_SIGNALS = SIGNALS[1:4]'),
    "full-time budget kept": ('reason = "full-time role" if says_full_time(raw.get("budget")) else drop_reason(cfg, item, now)', 'reason = drop_reason(cfg, item, now)'),
    "full-time flag only as boolean": ('        return flag.strip().lower() in ("true", "yes", "y", "1", "full-time", "full time")', '        return False'),
    "full-time flag 1 ignored": ('    return flag is True or (type(flag) is int and flag == 1)', '    return flag is True'),
    # a mistyped command must not lose leads (2 December 2026): stray words, carry-over of unmarked selections
    "stray words fail the run": ("    args, ignored = parser.parse_known_args(argv)", "    args, ignored = parser.parse_args(argv), []"),
    "ignored words not reported": ("    if ignored:" + NL + '        out["ignored_arguments"]', "    if False:" + NL + '        out["ignored_arguments"]'),
    "mark-sent leaves selection unmarked": ("                        state.mark_selection_sent(args.run)" + NL, ""),
    "collect ignores undelivered leads": ("HttpClient(cfg), now, state.undelivered())", "HttpClient(cfg), now, [])"),
    "select ignores carried judgments": ("args.input, notes, carried + earlier)", "args.input, notes, earlier)"),
    "selection stores no leads": ('state.save_selection(args.run, out["selected_ids"], out.pop("_picked"))', 'state.save_selection(args.run, out["selected_ids"], out.pop("_picked") and [])'),
    "carried flag missing": ('        current["carried_over"] = True', '        current["carried_over"] = False'),
    "finish hides undelivered leads": ("                        if pending:", "                        if False:"),
    "marked selection carried again": ('data.get("marked") is not False', 'data.get("marked") is None'),
    "report hides carried leads": ('(" (found by an earlier run that could not deliver it)" if', '("" if'),
    "carried lead ignores the rules": ("        if item is None or drop_reason(cfg, item, now):", "        if item is None:"),
    "carried lead sent twice": ("        if is_seen(item, seen) or (dropped", "        if False or (dropped"),
    "carried lead found again by link duplicated": ('next((by_link[k] for k in item["keys"] if k in by_link), None)', 'None'),
    "carried lead found again by id duplicated": ('current = by_id.get(item["id"]) or next(', 'current = next('),
    "two records of one post both carried": ("        elif current.get(\"carried_over\"):" + NL + "            continue", "        elif False:" + NL + "            continue"),
    "template body treated as the same post": ('if k.startswith("url:")}', '}'),
    "invalid carried score accepted": ('    if not valid_score(lead.get("score")) or not isinstance(lead.get("text", ""), str):', '    if not isinstance(lead.get("text", ""), str):'),
    "damaged carried budget accepted": ("    if not valid_https_url(lead[\"url\"]) or not carried_budget(lead.get(\"budget\")):", "    if not valid_https_url(lead[\"url\"]):"),
    "carried budget numbers unchecked": ("    return numbers_ok and all(", "    return True or all("),
    "carried title not cut": ('"title": lead["title"][:300]', '"title": lead["title"]'),
    "carried text not cut": ('"text": lead.get("text", "")[: cfg["max_text_chars"]]', '"text": lead.get("text", "")'),
    "carried bids unchecked": ('    if type(lead.get("bids")) is int:', '    if "bids" in lead:'),
    "carried leads lose to the window": ('carried = [i for i in order if i.get("carried_over")][: cfg["max_leads"]]', 'carried = []'),
    "carried leads break the cap": ("    room = cfg[\"max_leads\"] - len(carried)", "    room = cfg[\"max_leads\"]"),
    "score 0 rejects nothing": ("            rejected.add(jid)", "            pass"),
    "score 0 rejects any title": ("                and same_title(j.get(\"title\"), by_id[jid][\"title\"])):", "                ):"),
    "rejected lead still picked": ("        best.pop(jid, None)", "        pass"),
    "misspelt option accepted": ("    if options:", "    if False:"),
    "header hides carried leads": ('found = f", {earlier} of them found by an earlier run" if earlier else ""', 'found = ""'),
    "shared body beats carried lead": ('key=lambda i: (not i.get("carried_over"), -i["score"], i["age_hours"])', 'key=lambda i: (-i["score"], i["age_hours"])'),
    # owner's review of six runs (5 December 2026)
    "unreachable post kept": ('    if item.get("reach") in UNREACHABLE:', '    if False:'),
    "crowded post kept": ('comments > cfg["reach"]["max_comments"]:', 'comments > 10**9:'),
    "crowding limit off by one": ('comments > cfg["reach"]["max_comments"]:', 'comments >= cfg["reach"]["max_comments"]:'),
    "unknown reach accepted": ('        if reach not in REACH_KINDS and reach != REACH_UNCHECKED:', '        if False:'),
    "bad comment count accepted": ('        if comments is not None and (type(comments) is not int', '        if False and (type(comments) is not int'),
    "comment count not stored": ('            item["comments"] = comments', '            pass'),
    "reach not stored": ('        item["reach"] = reach', '        pass'),
    "forum replies not counted": ('                item["comments"] = posts - 1', '                pass'),
    "forum replies counted with the post": ('                item["comments"] = posts - 1', '                item["comments"] = posts'),
    "poster key missing": ('            keys.append("poster:" + digest(', '            keys.append("other:" + digest('),
    "poster key uses the whole text": ('.split()[:POSTER_KEY_WORDS]', '.split()'),
    "poster key ignores the poster": ('canonical_url(item["url"]) + "', '"'),
    "short posts get a poster key": ('        if len(opening) >= POSTER_KEY_MIN_WORDS:', '        if opening:'),
    "carried reach forgotten": ('"bids", "reach", "comments", "score", "reason")', '"bids", "score", "reason")'),
    "damaged carried reach kept": ('    if lead.get("reach") in REACH_KINDS or lead.get("reach") == REACH_UNCHECKED:', '    if "reach" in lead:'),
    "damaged carried comments kept": ('    if type(lead.get("comments")) is int and 0 <= lead["comments"] <= MAX_COMMENTS_SEEN:', '    if "comments" in lead:'),
    "select gives no warnings": ('    warnings = run_warnings(data.get("browser_plan"), data.get("searched"), notes or [])', '    warnings: list[str] = []'),
    "warnings left out of the report": ('        lines += [*warnings, ""]', '        pass'),
    "sign-in notes not warned": ('    if sign_in:', '    if False:'),
    "empty site not warned": ('        if done == 0 and planned:', '        if False:'),
    "reach line missing": ('        lines += [x for x in (_reach(lead),', '        lines += [x for x in ("",'),
    "unchecked reach not shown": ('        parts.append("Reach: not checked (open the post before replying)")', '        pass'),
    "proof never added": ('            lead["proof"] = found', '            pass'),
    "max_comments unchecked": ('    if type(cfg["reach"]["max_comments"]) is not int or cfg["reach"]["max_comments"] < 0:', '    if False:'),
    "poster keys never expire early": ('return poster_cutoff if key.startswith("poster:") else', 'return'),
    "poster key from too few words": ("POSTER_KEY_WORDS = 12", "POSTER_KEY_WORDS = 8"),
    "stale carried copy offered again": ("        if is_seen(item, seen) or (dropped and dropped.intersection(identity_keys(item))):", "        if is_seen(item, seen):"),
    "collect forgets dropped posts": ("                dropped.update(identity_keys(item))", "                pass"),
    "add keeps the stale carried copy": ("            stale = forget_carried(data, identity_keys(item))", "            stale = False"),
    "stale carried judgment kept": ('            data["carried_judgments"] = [j for j in judged if not', '            data["carried_judgments"] = [j for j in judged if False and not'),
    "bad reach loses the post": ('            reach = REACH_UNCHECKED' + NL, '            continue' + NL),
    "bad comment count loses the post": ('            comments = None' + NL, '            continue' + NL),
    "fixed field not reported": ("            if ignored:", "            if False:"),
    "sign-in dashes not normalised": ('SIGN_IN_RE.search(DASHES_RE.sub("-", n))', "SIGN_IN_RE.search(n)"),
    "no login needed raises the alarm": ('    r"|(?<!no )' + chr(92) + 'blogin', '    r"|' + chr(92) + 'blogin'),
    "older stronger lead hidden": ("            chosen += [i for i in fresh if i[\"id\"] not in ids][: room - len(chosen)]", "            pass"),
    "older leads break the cap": ("[: room - len(chosen)]", "[:99]"),
    "header hides older leads": ('found += f", {older} of them posted earlier" if older else ""', 'found += ""'),
    "empty run shows a shortfall count": ("    if 0 < len(picked) < min_leads:", "    if len(picked) < min_leads:"),
    "proof settings unchecked": ('            or any(not k.startswith("_") and (k not in keys', '            or any(False and (k not in keys'),
}


def suite_passes() -> bool:
    for name in [m for m in sys.modules if m in ("leadfinder", "install_into_nod") or m.startswith("test_")]:
        del sys.modules[name]
    suite = unittest.TestLoader().discover(str(TESTS))
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):  # CLI tests print JSON
        return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite).wasSuccessful()


def main() -> int:
    original = TARGET.read_bytes()
    survivors = []
    try:
        if not suite_passes():
            print("the unmodified code fails the tests; fix that first")
            return 1
        for name, (old, new) in MUTANTS.items():
            src = original.decode("utf-8")
            if old not in src:
                print(f"MISSING  {name} (the mutated text is no longer in leadfinder.py; update this list)")
                survivors.append(name)
                continue
            TARGET.write_bytes(src.replace(old, new, 1).encode("utf-8"))
            caught = not suite_passes()
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}")
            if not caught:
                survivors.append(name)
    finally:
        TARGET.write_bytes(original)
    print(f"{len(MUTANTS) - len(survivors)}/{len(MUTANTS)} caught; survivors: {survivors or 'none'}")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
