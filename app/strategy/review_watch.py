"""Reduce an already authorized pair of MCP results to an offline observation card.

No network access, private configuration, persistent data or current-quote fallback.
"""
from datetime import date, datetime
from math import isfinite
import re

from mcp_server.closed_research import _require
from mcp_server.p0_preview import SHANGHAI

RULES = ('rps120_ge70', 'above_ma20', 'ma20_up', 'pat_shrink_pullback_ma10')
EVIDENCE = {'rps70', 'above20', 'slope_up', 'orders5_in', 'strong_sector', 'profitable_growth'}
SEGMENTS = ('first_two_of_five_yi', 'middle_two_of_five_yi', 'final_day_yi')


def _time(text):
    stamp = datetime.fromisoformat(text)
    _require(stamp.utcoffset() is not None)
    return stamp.astimezone(SHANGHAI)


def _number(value):
    _require(type(value) in (float, int) and isfinite(value) and abs(value) < 1e10)
    return value


def _card(item, trading_day, position):
    m, p, st, orders = (item[k] for k in ('metrics', 'pullback', 'structure', 'orders'))
    _require('shrink10' in item['signals']['passed'] and type(item['name']) is str and item['name'].strip())
    values = {k: _number(m[k]) for k in (
        'close', 'ma10', 'ma20', 'ma20_slope', 'rps120', 'ret5', 'ret20', 'net5',
        'prior5', 'positive5', 'nonwinner_pct', 'volume_ratio')}
    _require(0 < m['ma20'] < m['close'] and m['ma20_slope'] > 0 and 70 <= m['rps120'] <= 100)
    _require(m['ma10'] > 0 and m['volume_ratio'] > 0 and 0 <= m['nonwinner_pct'] <= 100)
    _require(type(orders['continuous_days']) is int and orders['continuous_days'] >= 10)
    counts = [m['positive5'], orders['negative5'], orders['zero5']]
    _require(all(type(n) is int and n >= 0 for n in counts) and sum(counts) == 5)
    parts = [_number(orders[k]) for k in SEGMENTS]
    _require(abs(sum(parts)-m['net5']) < .000003)
    _require(abs(parts[2]-_number(m['main_net_amount'])) < .000002)
    evidence = item['evidence']
    passed, failed, missing = [set(evidence[k]) for k in ('passed', 'failed', 'missing')]
    _require(passed | failed | missing == EVIDENCE and len(passed)+len(failed)+len(missing) == 6)
    _require(item['score'] == len(passed) and {'rps70', 'above20', 'slope_up'} <= passed)
    _require('orders5_in' not in missing and ('orders5_in' in passed) == (m['net5'] > 0))
    prior = datetime.strptime(p['prior_session'], '%Y%m%d').date()
    _require(prior < trading_day)
    low, high = _number(p['prior_low']), _number(p['prior_high'])
    _require(0 < low <= high)
    current = [_number(st['support_low']), _number(st['support_high'])]
    _require(0 < current[0] <= current[1] <= m['close'])
    check = set(p['checks']['passed'])
    _require(not check.intersection(p['checks']['failed']+p['checks']['missing']))
    state = p['state']
    if state == 'shrink_reclaim_watch':
        _require({'tested_prior_band', 'closed_above_or_at_upper', 'shrink',
                  'at_or_above_ma20', 'rising_ma20'} <= check and 'pierced_lower' not in check)
        _require(m['close'] >= high - .005)
    elif state == 'undercut_recovered':
        _require({'tested_prior_band', 'pierced_lower', 'closed_above_or_at_upper'} <= check)
        _require(m['close'] >= high - .005)
    elif state == 'not_tested':
        _require('tested_prior_band' in p['checks']['failed'])
    else:
        state = 'review'
    resistance = st.get('resistance_low')
    if resistance is not None:
        _require(_number(resistance) >= m['close'])
    return dict(code=item['code'], name=str(item['name'])[:24], industry=str(item['industry'] or '行业未列')[:32],
                position=position, score=len(passed), passed=sorted(passed), failed=sorted(failed),
                missing=sorted(missing), metrics=values, parts=parts, state=state, prior=prior.isoformat(),
                band=[low, high], support=current, resistance=resistance)


def reduce_watch(screen, diagnosis):
    """Bind to one exact scan. Reject inconsistent provenance, quarantine bad rows individually."""
    day = date.fromisoformat(screen['trade_date'])
    for result in (screen, diagnosis):
        _require(result['trade_date'] == day.isoformat() and result['data_kind'] == 'REAL'
                 and result['live'] is False and result['available'] is True)
        generated = _time(result['generated_at'])
        _require(generated.date() >= day and generated <= _time(result['checked_at']))
    _require(screen['version'] == 'v45' and tuple(screen['keys']) == RULES
             and screen['order'] == 'rps120' and not any(screen[k] for k in ('custom','industry','preset')))
    stamp = _time(screen['generated_at'])
    _require(stamp.replace(microsecond=0) == _time(diagnosis['file_times']['factor_table']).replace(microsecond=0))
    _require(screen['factor_rows'] == screen['scope_rows'] == diagnosis['factor_rows'])
    _require(all(type(screen[k]) is int for k in ('factor_rows','complete_rows','matched')))
    _require(0 < screen['matched'] <= screen['complete_rows'] <= screen['scope_rows'])
    codes = screen['candidates']
    _require(len(codes) == len(set(codes)) == min(5,screen['matched'])
             and all(re.fullmatch(r'[0-9]{6}\.(?:SZ|SH|BJ)', c) for c in codes))
    _require(diagnosis['selection']['symbols'] == codes and diagnosis['selection']['strategy'] == 'all')
    items = diagnosis['candidates']
    _require(len(set(r['code'] for r in items)) == len(items) and all(r['code'] in codes for r in items))
    cards = []
    for item in items:
        try:
            cards.append(_card(item, day, codes.index(item['code'])+1))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            continue
    _require(cards)
    cards.sort(key=lambda r:r['position'])
    _require(all(a['metrics']['rps120'] >= b['metrics']['rps120'] for a,b in zip(cards,cards[1:])))
    return dict(day=day.isoformat(), total=screen['factor_rows'], valid=screen['complete_rows'],
                matched=screen['matched'], received=len(codes), cards=cards,
                factor=stamp.isoformat(timespec='seconds'),
                checked=[_time(r['checked_at']).isoformat(timespec='seconds') for r in (screen,diagnosis)])
