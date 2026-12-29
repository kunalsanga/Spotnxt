from .schemas import AIAnalysisResult

def calculate_score(ai_result: AIAnalysisResult, hours_since_post: int) -> dict:
    """
    Calculates a transparent 0-100 score based on weighted factors.
    
    Disqualification rules (score = 0):
    - Post is completely irrelevant to Meta/Facebook/Instagram advertising (is_relevant=False)
    
    NOT disqualified:
    - Post is relevant but author isn't a perfect ICP match (is_icp=False)
      → Still scored, just with reduced ICP component
    
    Strong prospects score 70-100.
    Moderate prospects score 40-69.
    Weak but relevant prospects score 1-39.
    Irrelevant posts score 0.
    """
    score = 0
    breakdown = {}
    disqualification_reason = None
    
    # 1. ONLY disqualify truly irrelevant posts
    if not ai_result.is_relevant:
        return {
            "total": 0,
            "breakdown": {"disqualified": True},
            "disqualification_reason": "Post is not related to Meta/Facebook/Instagram advertising or does not express a problem/pain."
        }
    
    # 2. ICP Fit (Max 25) - reduced if not a clear ICP match
    if ai_result.is_icp:
        breakdown['icp'] = 25
    else:
        # Relevant post but not a clear ICP match - still give partial credit
        # The pain/intent/fit scores will differentiate quality
        breakdown['icp'] = 5
    score += breakdown['icp']
    
    # 3. Pain (Max 25)
    pain_weights = {
        "ROAS Decline": 25, 
        "CPA Increase": 25, 
        "Scaling Problems": 25, 
        "Creative Fatigue": 15, 
        "Tracking/Attribution": 15, 
        "CPM Increase": 5, 
        "None": 0
    }
    breakdown['pain'] = pain_weights.get(ai_result.pain_category, 0)
    score += breakdown['pain']
    
    # 4. Intent (Max 20)
    intent_weights = {"HIGH": 20, "MEDIUM": 10, "LOW": 0}
    breakdown['intent'] = intent_weights.get(ai_result.intent_level, 0)
    score += breakdown['intent']
    
    # 5. Spotnxt Fit (Max 15)
    fit_weights = {"HIGH": 15, "MEDIUM": 7, "LOW": 0}
    breakdown['fit'] = fit_weights.get(ai_result.spotnxt_fit, 0)
    score += breakdown['fit']
    
    # 6. Recency (Max 5)
    breakdown['recency'] = 5 if hours_since_post <= 24 else (3 if hours_since_post <= 72 else 1)
    score += breakdown['recency']
    
    # 7. Company Fit (Max 10)
    company_weights = {"HIGH": 10, "MEDIUM": 5, "LOW": 0}
    breakdown['company'] = company_weights.get(ai_result.company_fit, 0)
    score += breakdown['company']
    
    # Generate disqualification reason if score is very low but post is relevant
    if score < 15 and ai_result.pain_category == "None" and ai_result.intent_level == "LOW":
        disqualification_reason = "Post mentions advertising but has no identifiable pain, intent, or Spotnxt fit."
    
    return {
        "total": min(score, 100),
        "breakdown": breakdown,
        "disqualification_reason": disqualification_reason
    }
