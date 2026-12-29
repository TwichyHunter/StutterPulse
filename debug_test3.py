import sys
sys.path.insert(0, r'C:\Users\paolo\Downloads\StutterPulse_code')

from core.detective import diagnose_session, _dict, _list_of_dicts, evaluate_anticheat_safety
from core.timeline import correlate_spikes, summarize_correlations
from core.native_helper import validate_native_event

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

# Monkey-patch to trace
original_correlate = correlate_spikes

# Test the full diagnose_session with tracing
# Let's trace inside diagnose_session by examining what happens

# First, let's see what classify_stutter does
from core.stutter_classifier import classify_stutter

enriched = diagnose_session({
    **base,
    "native_events": [event],
    "native_capture": {"dropped_events": 0, "clock_uncertainty_ms": 5.0},
})

print("ENRICHED timeline_correlations:", enriched.get("timeline_correlations"))
print("ENRICHED stutter_score:", enriched.get("stutter_score"))
print("ENRICHED primary_culprit:", enriched.get("primary_culprit"))

# Let's also check if there's an exception being caught silently
# by adding a custom trace

# Let me manually replicate the exact diagnose_session flow
print("\n--- Manual replicate ---")
payload = _dict(base)
payload["native_events"] = [event]
payload["native_capture"] = {"dropped_events": 0, "clock_uncertainty_ms": 5.0}

metrics = _dict(payload.get("metrics"))
spikes = _list_of_dicts(metrics.get("spikes"))
native_events = _list_of_dicts(payload.get("native_events"))

print("spikes:", spikes)
print("native_events:", native_events)
print("spikes and native_events truthy:", bool(spikes and native_events))

# Now do the try block
try:
    from core.timeline import correlate_spikes, summarize_correlations as summarize_correlations2
    
    native_meta = _dict(payload.get("native_capture"))
    raw_dropped = native_meta.get("dropped_events", 0)
    dropped = int(raw_dropped) if isinstance(raw_dropped, (int, float)) and raw_dropped >= 0 else 0
    raw_uncertainty = native_meta.get("clock_uncertainty_ms", 5.0)
    uncertainty = float(raw_uncertainty) if isinstance(raw_uncertainty, (int, float)) else 5.0
    
    print("About to call correlate_spikes...")
    correlations = correlate_spikes(
        spikes, native_events,
        capture_start_sec=float(metrics.get("start_rel_sec") or 0.0),
        capture_end_sec=(
            float(metrics["duration_sec"])
            if isinstance(metrics.get("duration_sec"), (int, float)) else None
        ),
        dropped_events=dropped,
        clock_uncertainty_ms=uncertainty,
    )
    print("correlate_spikes succeeded, len:", len(correlations))
    
    timeline_correlations = {
        "available": True,
        "causal_claim": False,
        "confidence_is_probability": False,
        "summary": summarize_correlations2(correlations),
        "correlations": [item.to_dict() for item in correlations[:50]],
    }
    print("timeline_correlations built:", timeline_correlations)
    
except Exception as e:
    import traceback
    print('EXCEPTION in try block:', type(e).__name__, e)
    traceback.print_exc()
