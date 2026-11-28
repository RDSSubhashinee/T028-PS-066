from src.triage import classify_call

def test_cardiac_arrest():
    call = {
        "complaint_category": "CARDIAC_ARREST",
        "symptom_flags": "",
        "caller_reported_age": 30
    }

    assert classify_call(call) == ("Critical", "P1")

def test_elder_fever():
    call={
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 80
    }
    assert classify_call(call)==("Low","P3")

def test_fracture():
    call={
        "complaint_category": "FRACTURE",
        "symptom_flags": "",
        "caller_reported_age": 30
    }
    assert classify_call(call)==("Moderate","P3")

def test_chest_pain():
    call={
        "complaint_category": "CHEST_PAIN",
        "symptom_flags": "",
        "caller_reported_age": 30
    }
    assert classify_call(call)==("High","P2")

def test_breathing_difficulty_cyanosis():
    call={
        "complaint_category": "BREATHING_DIFFICULTY",
        "symptom_flags": "CYANOSIS",
        "caller_reported_age": 30
    }
    assert classify_call(call)==("Critical","P1")

def test_fever():
    call={
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 30
    }
    assert classify_call(call)==("Low","P4")


def test_infant_fever():
    call = {
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 0
    }
    assert classify_call(call) == ("Low", "P3")


def test_age_76_fever():
    call = {
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 76
    }
    assert classify_call(call) == ("Low", "P3")


def test_age_1_fever():
    call = {
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 1
    }
    assert classify_call(call) == ("Low", "P4")


def test_elderly_fracture():
    call = {
        "complaint_category": "FRACTURE",
        "symptom_flags": "",
        "caller_reported_age": 80
    }
    assert classify_call(call) == ("Moderate", "P2")

def test_age_75_fever():
    call = {
        "complaint_category": "FEVER",
        "symptom_flags": "",
        "caller_reported_age": 75
    }
    assert classify_call(call) == ("Low", "P3")
