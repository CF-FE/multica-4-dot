"""CLOU-121 v2: fixed A/B coordinates and the native representative evidence contract."""
from datetime import datetime
from hashlib import sha256
import io
import json
import re
from uuid import UUID
import wave
from zipfile import ZipFile

ISSUE = '01a22d2f-8464-7f12-a083-6c92e2bb12c9'
PROJECT = 'be3d81b3-9bbd-4b58-98f6-6180911cea96'
WORKSPACE = 'e25be43b-82b6-419d-9085-bb5c5700b1af'
OWNER = '24b84d8a-54b6-4a42-8bf1-221ee61930cd'
REVIEWER = '57fee1c5-429c-4f28-86a6-1194def8b3bd'
COMPILER = 'c87fa721-5ae9-465d-b025-0158de0a80d3'
MEMBER = 'e4bbeb4b-52ec-44bd-94c1-0795c376ed05'
ASSEMBLY_APPROVAL = '01a278bd-bf16-77f3-b2f0-076000bea8b6'
ASSEMBLY_OWNER_RECEIPT = '01a278c8-df4f-7b16-8b71-fb1dec48665d'
TECHNICAL_REVIEW = '01a278c4-30af-7511-a67a-d41828117ba0'
REVIEW_PREFIX = 'FANREN-P023-REP-REVIEW/2 '
ADOPTION_PREFIX = 'FANREN-P023-REP-ADOPT/2 '
REVOCATION_PREFIX = 'FANREN-P023-REP-REVOKE/2'
EVIDENCE_SCHEMA = 'clou121.p023-representative.v2'
MANIFEST_SCHEMA = 'clou121.p023-representative-release.v2'
PURPOSE = 'c053_representative_only'
AB_NAME = 'P023-AB49.zip'
AB_AVAILABLE = '2026-12-16T08:01:34Z'
REVOCATION_SINCE = '2026-12-15T08:07:10Z'
RATE = 24000
BOUNDS = {'A': (0, 57600, 142080, 382080, 497280), 'B': (0, 57600, 142080, 317280, 432480)}
MEDIA_SHA = {'A': 'f95ed104d55215951c0d4a357be5b6ea245c0198c160dc1852a8fdfb97a60cb5',
             'B': '9472cb72be3a76fc76e38374b2635af4109871c7afdb3bc69ec7b6e9e528672f'}
BINDING = dict(issue_id=ISSUE, freeze_sha256='4a86266d9baa6416382f84bf2ed1fc30c1ba1743a8fe7115c834d368de799767',
               slot='T023_000_032', job=30788, source_sha256='65c314e1004a8c274ece8d26964ddc3e514c7591a5e4d6a322386c28d2316f9e',
               candidate_sha256='42b97b3341384b00d31ca4bb1971a031b721ccb198bf39c294a96c740b8796ae',
               assembly_receipt_sha256='2552510f39aef43970835d2c31e40332e927cdcc38021aac96a9035a36614c80',
               ab_sha256='527219854fba7a3224b660cefc139ca861131f85628eb7b44228c5cff09f8341')
FADES = {'A': ((198120, 216360), (255360, 275040), (295440, 307440), (341640, 357480)),
         'B': ((198120, 198360), (237360, 237600), (258000, 258240), (292440, 292680))}
WORD_CHECKS = ('exact_word', 'no_omission_or_repeat', 'tail_complete')
FADE_CHECKS = ('fade_1', 'fade_2', 'fade_3', 'fade_4')
EXCHANGES = ('exchange_021_022', 'leading_exchange', 'trailing_exchange')
CHECKS = (*WORD_CHECKS, 'voice_and_pace', *FADE_CHECKS, *EXCHANGES)
NOTE_KEYS = ('id', 'issue_id', 'author_type', 'author_id', 'source_task_id', 'revision', 'created_at', 'updated_at', 'content')
RUN_KEYS = ('id', 'issue_id', 'workspace_id', 'agent_id', 'status', 'started_at', 'completed_at')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def require_native_revocation_snapshot():
    raise ValueError('native revocation completeness unproven: missing authoritative root coverage and a stable whole-issue comment/revision snapshot')


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')


def decode(data):
    def unique(pairs):
        fields = dict(pairs)
        require(len(fields) == len(pairs), 'duplicate evidence field')
        return fields

    def reject_constant(_):
        raise ValueError('non-finite JSON constant')

    return json.loads(data, object_pairs_hook=unique, parse_constant=reject_constant)


def uuid(value):
    try:
        key = UUID(value)
        return key.int != 0 and str(key) == value
    except (TypeError, ValueError, AttributeError):
        return False


def is_hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def instant(value):
    require(isinstance(value, str), 'missing native timestamp')
    stamp = datetime.fromisoformat(value)
    require(stamp.utcoffset() is not None, 'native timestamp must be timezone-aware')
    return stamp


def media_identity(version):
    return dict(sha256=MEDIA_SHA[version], sample_rate_hz=RATE, frames=BOUNDS[version][-1])


def verify_ab_bundle(raw):
    require(digest(raw) == BINDING['ab_sha256'], 'wrong original P023 A/B package')
    with ZipFile(io.BytesIO(raw)) as archive:
        for version in BOUNDS:
            wav = archive.read(f'review49-{version}.wav')
            meta = media_identity(version)
            require(digest(wav) == meta['sha256'], f'wrong A/B direct WAV: {version}')
            with wave.open(io.BytesIO(wav), 'rb') as stream:
                require(stream.getparams()[:4] == (1, 2, RATE, meta['frames']) and stream.getcomptype() == 'NONE'
                        and len(stream.readframes(meta['frames'])) == 2 * meta['frames'], f'wrong direct WAV format: {version}')


def covers(spans, start, end):
    cursor = start
    for lo, hi in sorted(spans):
        if lo > cursor:
            return False
        cursor = max(cursor, hi)
        if cursor >= end:
            return True
    return False


# Frozen extracts identify what was actually measured or reported, not blanket approvals.
QUALITY_ORIGINALS = {
    'freeze': {'01a27dde-f7a5-7e45-8b3f-a94ad91da5c6': '6b5b90b82b013daa5783f74cc9374b073947b7821827e82387ab1bc90bc043c7'},
    'model': {'01a27ded-a2d7-7c5b-97f6-614367b54710': '5f1a5a3c6b645d85048a57e6f788dce2d85eb1526c57fb01f51c007015a8fb96'},
    'pcm': {'01a27e0c-777b-7b72-8186-589f2a1dda3f': 'f3e5a61bd66e822881f6a36084101fae8a8862dffe37165d3ea8bc438ec0121e'},
    'feedback': {
        '01a27df6-5f7e-7f13-a209-fb58fde7158b': '94d229f54a8fb60b1887b11ba94b17bc58ddd9231cc6ddef21b237cd410acd3f',
        '01a27e07-b6ff-7ad3-8486-a6494f340ba6': '508b127dcdb72122cc6565406ccdb8bf1ee7e79901ff4f8f57bf590af7c1d2e3',
    },
}
FROZEN_SPEECH = '醒来就多懂了不少事咱们之间的感应虽淡主人的心情我还觉得到'
FINDINGS = (*CHECKS, 'explanatory_tone', 'model_disagreement')


def validate_corroboration(review, sources, rq):
    require(review.keys() - {'asr_resolution'} == {'binding', 'independent', 'method', 'count_basis', 'spoken_han', 'checks',
                              'mode', 'direct_listening', 'final_listening_required', 'unresolved',
                              'sources', 'findings'} and review['direct_listening'] is False
            and review['final_listening_required'] is False and review['unresolved'] == [],
            'unresolved dispute, required final listening or conflicting coverage')
    findings = review['findings']
    require(isinstance(findings, dict) and findings.keys() == set(FINDINGS)
            and all(isinstance(v, str) and v.strip() for v in findings.values()),
            'missing individual dispositions')
    # The existing model contradicted the frozen line. Waveform checks and short
    # feedback alone cannot settle that question. Either source below can.
    refs = review['sources']
    alternatives = {'asr', 'listening_report'}
    require(isinstance(refs, dict) and set(QUALITY_ORIGINALS) <= refs.keys()
            and refs.keys() & alternatives and not refs.keys() - QUALITY_ORIGINALS.keys() - alternatives,
            'missing or unsupported basis for P023')
    originals = {n['id']: n for n in sources}
    require(len(originals) == len(sources), 'ambiguous source')
    seen = set()
    for kind, group in refs.items():
        require(isinstance(group, list) and group, 'empty evidence group')
        for ref in group:
            note = originals.get(ref['id'])
            require(note and uuid(note['id']) and note['id'] not in seen and note['issue_id'] == ISSUE
                    and not note.get('deleted_at') and not note.get('revoked_at')
                    and type(ref['revision']) is int and ref['revision'] > 0
                    and ref == dict(id=note['id'], revision=note['revision'], sha=digest(note['content'].encode()))
                    and instant(note['created_at']) <= instant(note['updated_at']) < instant(rq['created_at']),
                    'missing, changed or late evidence')
            seen.add(note['id'])
            if kind in QUALITY_ORIGINALS:
                require(ref['revision'] == 1 and QUALITY_ORIGINALS[kind].get(note['id']) == ref['sha'],
                        'not the frozen quality evidence')
                continue
            reviewer = note['author_type'] == 'agent' and note['author_id'] == REVIEWER and uuid(note['source_task_id'])
            require(instant(note['created_at']) >= instant(AB_AVAILABLE), 'report predates A/B')
            if kind == 'asr':
                report = note_payload(note, 'FANREN-P023-ASR/1 ')
                require(reviewer and report.keys() == {'candidate_sha256', 'engine', 'transcript', 'artifact_sha256', 'frames'}
                        and isinstance(report['engine'], str) and report['engine'].strip()
                        and is_hash(report['artifact_sha256']) and report['frames'] == BOUNDS['B'][3] - BOUNDS['B'][2],
                        'missing same-cut ASR report')
            else:
                report = note_payload(note, 'FANREN-P023-HEARING/1 ')
                require((reviewer or (note['author_type'] == 'member' and note['author_id'] == MEMBER))
                        and report.keys() == {'candidate_sha256', 'transcript', 'tail_complete', 'no_omission_or_repeat'}
                        and report['tail_complete'] is True and report['no_omission_or_repeat'] is True,
                        'not an explicit listening report')
            require(report['candidate_sha256'] == BINDING['candidate_sha256']
                    and isinstance(report['transcript'], str), 'wrong candidate or transcript')
            observed = re.sub(r'[，。！？、,.!?\s]', '', report['transcript'])
            if kind == 'asr' and observed != FROZEN_SPEECH:
                resolution = review.get('asr_resolution')
                require(observed == FROZEN_SPEECH.replace('虽淡', '虽但')
                        and isinstance(resolution, dict)
                        and resolution.keys() == {'source', 'position', 'observed', 'expected', 'reason'}
                        and resolution['source'] == ref and resolution['position'] == 18
                        and resolution['observed'] == '但' and resolution['expected'] == '淡'
                        and isinstance(resolution['reason'], str) and resolution['reason'].strip(),
                        'independent resolution of ASR discrepancy required')
            else:
                require(observed == FROZEN_SPEECH, 'disputed speech')
                if kind == 'asr':
                    require('asr_resolution' not in review, 'stale ASR resolution')
    require('asr' in refs or 'asr_resolution' not in review, 'unbound ASR resolution')


def validate_listening(review, sources=(), rq=None):
    require(review['binding'] == BINDING and review['independent'] is True, 'review has wrong scope or lacks independence')
    require(review['count_basis'] == 'verified_spoken' and isinstance(review['method'], str)
            and review['method'].strip(), 'missing independent listening method or actual spoken count')
    outcomes = review['checks']
    require(outcomes.keys() == set(CHECKS) and all(v is True for v in outcomes.values()), 'incomplete independent P023 verdicts')
    count = review['spoken_han']
    require(type(count) is int and count > 0, 'missing actual spoken count')
    pace_percent(count, 171840)
    require(review.get('final_listening_required', False) is False and review.get('unresolved', []) == [],
            'open dispute or required final listening')
    if review['mode'] == 'corroborated':
        validate_corroboration(review, sources, rq)
        return count
    require(review.get('direct_listening', True) is True, 'direct listening denied')
    mode, listening = review['mode'], review['listening']
    require(mode in ('whole', 'segmented') and listening.keys() == BOUNDS.keys(), 'missing A/B listening coverage')
    for version, bounds in BOUNDS.items():
        track = listening[version]
        require(all(type(track[k]) is type(v) and track[k] == v for k, v in media_identity(version).items()),
                f'wrong direct WAV, sample rate or frame count: {version}')
        clips = track['clips']
        require(type(clips) is list and 1 <= len(clips) <= 64, f'no bounded listening clips: {version}')
        measured = []
        for clip in clips:
            lo, hi = clip['start_frame'], clip['end_frame']
            checks = clip['checks']
            require(type(lo) is type(hi) is int and 0 <= lo < hi <= bounds[-1]
                    and type(checks) is list and checks and all(k in CHECKS for k in checks)
                    and len(set(checks)) == len(checks), f'invalid listening clip: {version}')
            measured.append((lo, hi, checks))
        spans = [(lo, hi) for lo, hi, _ in measured]
        require(spans == [(0, bounds[-1])] if mode == 'whole' else covers(spans, 0, bounds[-1]),
                f'not covered from first to last frame: {version}')
        p023 = (bounds[2], bounds[3])
        windows = {**{k: (p023,) for k in WORD_CHECKS}, 'voice_and_pace': ((bounds[0], bounds[1]), p023),
                   **{k: (window,) for k, window in zip(FADE_CHECKS, FADES[version])}}
        for key, windows_for_key in windows.items():
            marked = [(lo, hi) for lo, hi, checks in measured if key in checks]
            require(all(covers(marked, *window) for window in windows_for_key), f'no measured coverage for {version} {key}')
        for n, key in enumerate(EXCHANGES):
            require(any(lo <= bounds[n] and bounds[n+2] <= hi and key in checks for lo, hi, checks in measured),
                    f'no continuous listening across {version} {key}')
    return count


def pace_percent(count, effective):
    numerator, denominator = count * RATE * 1095, effective * 47
    require(numerator >= 90 * denominator, 'actual spoken pace below frozen 90%')
    require(count == 28, 'spoken count differs from frozen P023')
    return numerator / denominator


def reference(comment):
    return dict(comment_id=comment['id'], revision=comment['revision'],
                content_sha256=digest(comment['content'].encode('utf-8')), run_id=comment['source_task_id'])


SAMPLE_PREFIX = "FANREN-P023-SAMPLE-ADOPT/1 "


def note_payload(comment, prefix):
    # Decode one marked object without normalizing the bytes used by reference().
    text = comment["content"]
    marker = prefix.rstrip()
    tags = list(re.finditer(r"(?m)^[ \t]*(FANREN-P023-[A-Z0-9-]+/[0-9]+)(?=[ \t\r\n])", text))
    require(len(tags) == 1 and tags[0].group(1) == marker, "missing or ambiguous marker")
    rest = text[tags[0].end():].lstrip(" \t\r\n")
    _, end = json.JSONDecoder().raw_decode(rest)
    payload = decode(rest[:end])
    tail = rest[end:]
    require(type(payload) is dict and (not tail.strip() or
            (re.match(r"^[ \t]*\r?\n", tail) and not re.search(r"(?m)^[ \t]*[\[{]",tail))),
            "ambiguous trailing evidence")
    return payload


def verify_note(note, run, author):
    require(note['issue_id'] == ISSUE and note['author_type'] == 'agent' and note['author_id'] == author
            and uuid(note['id']) and uuid(note['source_task_id']) and type(note['revision']) is int and note['revision'] >= 1
            and isinstance(note['content'], str) and not (note.get('deleted_at') or note.get('revoked_at')),
            'wrong native comment issue, author, revision or deletion state')
    require(run['id'] == note['source_task_id'] and run['issue_id'] == ISSUE and run['workspace_id'] == WORKSPACE
            and run['agent_id'] == author and run['status'] == 'completed', 'wrong native Run issue, owner or terminal state')
    require(instant(run['started_at']) <= instant(note['created_at']) <= instant(note['updated_at'])
            <= instant(run['completed_at']), 'comment not within the authenticated Run')


def validate_evidence(evidence, *, sample=None):
    require(evidence['schema'] == EVIDENCE_SCHEMA and evidence['binding'] == BINDING, 'wrong sealed evidence version or frozen binding')
    review, adoption = evidence['review'], evidence['adoption']
    rq, aq = review['comment'], adoption['comment']
    require(REVIEWER not in (OWNER, COMPILER), 'reviewer is not independent of the adopter or compiler')
    verify_note(rq, review['run'], REVIEWER)
    verify_note(aq, adoption['run'], OWNER)
    require(rq['id'] != TECHNICAL_REVIEW and aq['id'] not in (rq['id'], ASSEMBLY_APPROVAL, ASSEMBLY_OWNER_RECEIPT)
            and rq['source_task_id'] != aq['source_task_id'] and instant(rq['created_at']) >= instant(AB_AVAILABLE),
            'not a distinct same-version listening review and adoption')
    require(instant(rq['updated_at']) < instant(aq['created_at'])
            and instant(review['run']['completed_at']) <= instant(aq['created_at']), 'native review must complete before adoption')
    review_ref = reference(rq)
    if sample is not None:
        # Only a separately enrolled, independently assessed revision is eligible.
        # No spoken count, delivery conformance or production approval is inferred.
        require(sample == review_ref and rq["revision"] == aq["revision"] == 1,
                "unverified review or edited sample adoption")
        approval = note_payload(aq, SAMPLE_PREFIX)
        require(approval == dict(candidate_sha256=BINDING["candidate_sha256"], purpose=PURPOSE,
                    review_id=rq["id"], review_sha256=review_ref["content_sha256"],
                    decision="adopt_voice_and_rhythm_only", material_objections=[],
                    deferred=["spoken_count","final_listening","master_joins"]),
                "sample scope or material objections not resolved")
        return review_ref, reference(aq), None
    approval = note_payload(aq, ADOPTION_PREFIX)
    require(approval == dict(binding=BINDING, purpose=PURPOSE, review=review_ref),
            'native adoption does not cite the exact review revision, body and representative purpose')
    count = validate_listening(note_payload(rq, REVIEW_PREFIX), review.get('sources', ()), rq)
    return review_ref, reference(aq), count


def build_manifest(evidence_raw, publisher, verified_at, policy_sha256, *, sample=None):
    evidence = decode(evidence_raw)
    review, adoption, _ = validate_evidence(evidence, sample=sample)
    require(publisher['issue_id'] == ISSUE and publisher['workspace_id'] == WORKSPACE
            and publisher['agent_id'] == OWNER and uuid(publisher['id']) and publisher['status'] == 'running'
            and publisher['completed_at'] is None and publisher['id'] not in (review['run_id'], adoption['run_id'])
            and instant(verified_at) >= max(instant(publisher['started_at']), instant(evidence['adoption']['run']['completed_at'])),
            'seal must come from a distinct live owner Run after adoption')
    return dict(schema=MANIFEST_SCHEMA, binding=BINDING, policy_sha256=policy_sha256,
                evidence_sha256=digest(evidence_raw), review=review, adoption=adoption,
                publisher=publisher, verified_at=verified_at)
