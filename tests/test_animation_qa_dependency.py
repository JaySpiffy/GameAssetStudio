import sys
from PIL import Image
from studio_runtime.animation_motion_review import review_articulation


def test_missing_cv2_produces_actionable_warning_without_passing_motion(monkeypatch):
    monkeypatch.setitem(sys.modules, 'cv2', None)
    frames = [Image.new('RGBA', (32,32), 'white') for _ in range(2)]
    result = review_articulation(frames, required=True)
    assert result['status'] == 'unavailable'
    assert result['flags'] == ['articulation_review_unavailable']
    assert result['dependency'] == 'opencv-python-headless'
    assert result['human_review_required'] is True
