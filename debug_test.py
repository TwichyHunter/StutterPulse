import sys
sys.path.insert(0, r'C:\Users\paolo\Downloads\StutterPulse_code')

from core.detective import diagnose_session
from core.detective import _list_of_dicts, _dict
from core.native_helper import validate_native_event
from core.timeline import normalize_event, correlate_spikes, summarize_correlations

spike = {
    "t_rel_sec": 10.0, "start_sec": 10.0, "end_sec": 10.1,
    "frametime_ms": 120.0, "baseline_ms": 16.0,
}
event = {
    "kind": "dpc", "timestamp_us": 10_010_000, "duration_us": 900,
    "process_id": None, "thread_id": None, "cpu": 0,
    "label": "example.sys", "attribution": "unattributed",
    "event_id": -1, "opcode": 68,
}
base = {
    "target_app": "Game.exe",
    "metrics": {"valid": True, "duration_sec": 30.0, "summary": {}, "spikes": [spike]},
    "system_samples": [],
}

# Test without native_events (plain)
plain = diagnose_session(dict(base))
print("PLANE timeline_correlations:", plain.get("timeline_correlations"))

# Test with native_events (enriched)
enriched = diagnose_session({
    **base,
    "native_events": [event],
    "native_capture": {"dropped_events": 0, "clock_uncertainty_ms": 5.0},
})
print("ENRICHED timeline_correlations:", enriched.get("timeline_correlations"))

# Now let's manually test the correlation flow
print("\n--- Manual correlation test ---")
native_events_list = _list_of_dicts([event])
spikes_list = _list_of_dicts(base["metrics"]["spikes"])
print("spikes_list:", spikes_list)
print("native_events_list:", native_events_list)

if spikes_list and native_events_list:
    try:
        correlations = correlate_spikes(
            spikes_list, native_events_list,
            capture_start_sec=float(base["metrics"].get("start_rel_sec") or 0.0),
            capture_end_sec=(
                float(base["metrics"]["duration_sec"])
                if isinstance(base["metrics"].get("duration_sec"), (int, float)) else None
            ),
            dropped_events=0,
            clock_uncertainty_ms=5.0,
        )
        print('correlate_spikes OK, len:', len(correlations))
        print('correlations[0].status:', correlations[0].status if correlations else 'N/A')
    except Exception as e:
        import traceback
        print('EXCEPTION in correlate_spikes:', type(e).__name__, e)
        traceback.print_exc()

# Test normalize_event on the event
print("\n--- normalize_event test ---")
try:
    normalized = normalize_event(event)
    print('normalize_event OK:', normalized)
except Exception as e:
    import traceback
    print('EXCEPTION in normalize_event:', type(e).__name__, e)
    traceback.print_exc()

# Test validate_native_event on the event
print("\n--- validate_native_event test ---")
try:
    validated = validate_native_event(event)
    print('validate_native_event OK:', validated)
except Exception as e:
    import traceback
    print('EXCEPTION in validate_native_event:', type(e).__name__, e)
    traceback.print_exc()
