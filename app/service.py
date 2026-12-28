import json
import logging
import secrets
from collections.abc import Collection
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import accounts, ai
from app.models import AiPick, DayLog, KakaoAccount, NextTrial, PushSub, SentMessage, TestTrial, Trial, TrialOwner, WeekDecision
from app.plan import DAYS, MAX_LEVEL, PlanDay, Profile, build_plan, candidates, choose_variant, floor_ok
from app.risk import LIMITS, assess

log = logging.getLogger("watchme.ai")
AI_REQUEST_MAX = 100
AI_REASON_DEFAULT = "요청에 맞춰 일부 메뉴를 뺐어요"
RETENTION_DAYS = 90  # 체험 종료 후 보관 기간 (시작 화면 안내와 같게)
SENT_KEEP_DAYS = 40  # 중복 발송 방지 기록은 이만큼만 (체험 30일 + 여유)
SETUP_CHOICES = {
    "diet_style": {"veg", "meat", "mixed"},
    "lunch_place": {"home", "out", "store"},
    "breakfast": {"skip", "light", "full"},
    "exercise_min": {10, 25, 45},
}


class InvalidSetup(ValueError):
    pass


def start_trial(db: Session, sex: str, age: int, height_cm: float, weight_kg: float, today: date, stats: dict | None = None) -> Trial:
    a = assess(sex, age, height_cm, weight_kg, stats=stats)  # 검증 겸 계획 종류 결정
    trial = Trial(
        token=secrets.token_urlsafe(16),
        start_date=today,
        sex=sex,
        age=age,
        height_cm=height_cm,
        weight_kg=weight_kg,
        plan_variant=choose_variant(a),
    )
    db.add(trial)
    db.commit()
    return trial


def get_trial(db: Session, token: str) -> Trial | None:
    return db.get(Trial, token)


def save_day(db: Session, token: str, day: int, kept: bool, weight_kg: float | None) -> None:
    if not 1 <= day <= DAYS:
        raise ValueError(f"day는 1~{DAYS}")
    lo, hi = LIMITS["weight_kg"]
    if weight_kg is not None and not lo <= weight_kg <= hi:
        raise ValueError(f"몸무게는 {lo}~{hi}kg")
    log = db.get(DayLog, (token, day)) or DayLog(token=token, day=day)
    log.kept, log.weight_kg = kept, weight_kg
    db.add(log)
    try:
        db.commit()
    except IntegrityError:  # 두 번 연달아 눌러 다른 요청이 먼저 저장함 → 그 기록을 고친다
        db.rollback()
        log = db.get(DayLog, (token, day))
        log.kept, log.weight_kg = kept, weight_kg
        db.commit()


def save_setup(db: Session, token: str, diet_style: str, lunch_place: str, breakfast: str, exercise_min: int, free_days: list[int]) -> None:
    answers = dict(diet_style=diet_style, lunch_place=lunch_place, breakfast=breakfast, exercise_min=exercise_min)
    for key, value in answers.items():
        if value not in SETUP_CHOICES[key]:
            raise InvalidSetup("선택지 중에서 골라 주세요")
    days = sorted(set(free_days))
    if len(days) != 2 or len(free_days) != 2 or not all(0 <= d <= 6 for d in days):
        raise InvalidSetup("자유 한 끼 요일은 서로 다른 2개를 골라 주세요")
    trial = db.get(Trial, token)
    for key, value in answers.items():
        setattr(trial, key, value)
    trial.free_days = ",".join(map(str, days))
    db.commit()


def profile_of(trial: Trial) -> Profile:
    a, b = (int(d) for d in trial.free_days.split(","))
    return Profile(trial.plan_variant, trial.diet_style, trial.lunch_place, trial.breakfast, trial.exercise_min, (a, b))


def get_decisions(db: Session, token: str) -> dict[int, int]:
    rows = db.scalars(select(WeekDecision).where(WeekDecision.token == token))
    return {r.week: r.level for r in rows}


def get_ai_pick(db: Session, token: str) -> AiPick | None:
    return db.get(AiPick, token)


def excluded_of(db: Session, token: str) -> frozenset[str]:
    pick = get_ai_pick(db, token)
    return frozenset(json.loads(pick.excluded)) if pick and pick.status == "ok" else frozenset()


def plan_for(db: Session, trial: Trial) -> list[PlanDay]:
    """계획을 만드는 곳은 모두 여기를 거친다(강도 결정 + AI 제외 목록)."""
    return build_plan(profile_of(trial), trial.start_date, trial.token,
                      get_decisions(db, trial.token), excluded_of(db, trial.token))


def apply_ai_request(db: Session, trial: Trial, text: str) -> AiPick | None:
    """설정 직후 한 줄 요청을 AI에 보내 뺄 후보를 고른다. 실패해도 설정은 그대로(기본 계획)."""
    text = text.strip()[:AI_REQUEST_MAX]
    if not text:
        return None
    existing = db.get(AiPick, trial.token)
    if existing:
        return existing
    profile = profile_of(trial)
    cands = candidates(profile)
    gone, reason = frozenset(), ""
    try:
        pick = ai.choose(text, {k: v.replace("{m}", "N") for k, v in cands.items()})
    except ai.AiError as e:  # 요청 문장은 로그에 남기지 않는다
        log.warning("ai pick failed: %s", e.kind)
        status = "failed"
    else:
        gone = frozenset(cands[k] for k in pick.exclude)
        if not floor_ok(profile, gone):
            log.warning("ai pick failed: floor")
            status, gone = "failed", frozenset()
        elif gone:
            status, reason = "ok", pick.reason or AI_REASON_DEFAULT
        else:
            status = "empty"
    row = AiPick(token=trial.token, request=text, status=status,
                 excluded=json.dumps(sorted(gone), ensure_ascii=False), reason=reason)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:  # 두 번 연달아 눌러 다른 요청이 먼저 저장함 → 그쪽 결과를 쓴다
        db.rollback()
        return db.scalars(select(AiPick).where(AiPick.token == trial.token)).one()
    return row


def decide_level(db: Session, token: str, week: int, up: bool) -> int:
    decisions = get_decisions(db, token)
    if not 1 <= week <= 4:
        raise ValueError("이 주차는 결정할 수 없어요")
    if week in decisions:  # 버튼을 두 번 누름: 첫 결정 유지
        return decisions[week]
    prev = decisions[max(decisions)] if decisions else 0
    level = min(prev + 1, MAX_LEVEL) if up else prev
    db.add(WeekDecision(token=token, week=week, level=level))
    try:
        db.commit()
    except IntegrityError:  # 두 번 연달아 눌러 다른 요청이 먼저 저장함 → 그쪽 결정을 쓴다
        db.rollback()
        return db.get(WeekDecision, (token, week)).level
    return level


def get_logs(db: Session, token: str) -> list[DayLog]:
    return list(db.scalars(select(DayLog).where(DayLog.token == token).order_by(DayLog.day)))


def latest_weight(trial: Trial, logs: list[DayLog]) -> float:
    """마지막으로 적은 체중(logs는 날짜순). 없으면 시작 체중."""
    return next((log.weight_kg for log in reversed(logs) if log.weight_kg is not None), trial.weight_kg)


def current_day(trial: Trial, today: date) -> int:
    return min(max((today - trial.start_date).days + 1, 1), DAYS)


def next_trial(db: Session, trial: Trial, today: date, stats: dict | None = None) -> Trial:
    """다음 30일 도전: 지금 체중(마지막 기록, 없으면 시작 체중)으로 새 체험, 맞춤 답변 복사. 한 체험에서 한 번만."""
    done = db.get(NextTrial, trial.token)
    if done:
        return db.get(Trial, done.next_token)
    new = start_trial(db, trial.sex, trial.age, trial.height_cm, latest_weight(trial, get_logs(db, trial.token)),
                      today=today, stats=stats)
    p = profile_of(trial)
    save_setup(db, new.token, p.diet_style, p.lunch_place, p.breakfast, p.exercise_min, list(p.free_days))
    pick = get_ai_pick(db, trial.token)
    if pick:  # AI는 다시 부르지 않고 같은 결과를 이어 쓴다
        db.add(AiPick(token=new.token, request=pick.request, excluded=pick.excluded, reason=pick.reason,
                      status=pick.status))
    if db.get(TestTrial, trial.token):  # 테스트 체험의 다음 도전도 테스트 (NextTrial보다 먼저: autoflush가 경합 처리 앞에서 터지지 않게)
        db.add(TestTrial(token=new.token))
    db.add(NextTrial(token=trial.token, next_token=new.token))
    try:
        db.commit()
    except IntegrityError:  # 두 번 연달아 눌러 다른 요청이 먼저 저장함 → 방금 만든 체험은 지우고 그쪽으로
        db.rollback()
        db.delete(new)
        db.commit()
        return db.get(Trial, db.scalar(select(NextTrial.next_token).where(NextTrial.token == trial.token)))
    owner = accounts.owner_of(db, trial.token)
    if owner:
        accounts.link(db, new.token, owner.kakao_id)
    return new


def _delete_trials(db: Session, tokens: Collection[str]) -> int:
    """체험과 딸린 기록 삭제(커밋은 부르는 쪽). SQLite는 FK cascade가 기본으로 꺼져 있어 기록부터 직접 지움."""
    for model in (WeekDecision, DayLog, AiPick, TrialOwner, TestTrial, PushSub):
        db.execute(delete(model).where(model.token.in_(tokens)))
    db.execute(delete(NextTrial).where(NextTrial.token.in_(tokens) | NextTrial.next_token.in_(tokens)))
    return db.execute(delete(Trial).where(Trial.token.in_(tokens))).rowcount


def delete_records(db: Session, token: str) -> list[str]:
    """사용자가 직접 지우기: 이 체험과 앞뒤로 이어진 도전 전부.

    남은 체험이 없는 카카오 계정도 지우고, 카카오 쪽 연결을 끊을 수 있게 그 암호화 토큰을 돌려준다."""
    tokens = {token}
    while True:
        links = db.scalars(select(NextTrial).where(NextTrial.token.in_(tokens) | NextTrial.next_token.in_(tokens))).all()
        found = tokens | {t for link in links for t in (link.token, link.next_token)}
        if found == tokens:
            break
        tokens = found
    owners = db.scalars(select(TrialOwner.kakao_id).where(TrialOwner.token.in_(tokens)).distinct()).all()
    _delete_trials(db, tokens)
    gone = db.scalars(select(KakaoAccount).where(
        KakaoAccount.kakao_id.in_(owners), ~KakaoAccount.kakao_id.in_(select(TrialOwner.kakao_id)))).all()
    refresh_tokens = [acc.refresh_token_enc for acc in gone if acc.refresh_token_enc]
    ids = [acc.kakao_id for acc in gone]
    db.execute(delete(SentMessage).where(SentMessage.kakao_id.in_(ids)))
    db.execute(delete(KakaoAccount).where(KakaoAccount.kakao_id.in_(ids)))
    db.commit()
    return refresh_tokens


def purge_expired(db: Session, today: date) -> int:
    """보관 기간이 끝난 체험과 기록 삭제. 삭제한 체험 수 반환."""
    cutoff = today - timedelta(days=DAYS + RETENTION_DAYS)
    n = _delete_trials(db, db.scalars(select(Trial.token).where(Trial.start_date <= cutoff)).all())
    # 남은 체험이 없는 카카오 계정은 토큰째 삭제
    orphans = select(KakaoAccount.kakao_id).where(~KakaoAccount.kakao_id.in_(select(TrialOwner.kakao_id)))
    db.execute(delete(SentMessage).where(
        SentMessage.kakao_id.in_(orphans) | (SentMessage.day < today - timedelta(days=SENT_KEEP_DAYS))))
    db.execute(delete(KakaoAccount).where(KakaoAccount.kakao_id.in_(orphans)))
    db.commit()
    return n
