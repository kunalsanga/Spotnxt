from agents.state import AgentState

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

# ----------------------------------
# FRAMEWORK AUDIT TEMPLATES
# ----------------------------------

# (AUDIT_TEMPLATES static mapping removed in favor of dynamic visual LLM parsing)

# ----------------------------------
# CREATIVE AUDIT NODE
# ----------------------------------

async def creative_audit_node(state: AgentState):
    """
    Audits creatives based on their detected framework.
    Enriches audit with AI visual/video analysis results.
    Provides detailed audit flow logging of framework analysis per creative.
    """
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    
    # Create new state dict
    new_state = dict(state)
    creatives = new_state.get("creatives", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="audit_creatives",
            file_name="creative_audit.py",
            input_data={
                "creatives_count": len(creatives)
            }
        )
        audit_logger.log_processing_step("Analyzing creatives for specific visual issues...")
        
    framework_counts = {}
    issues_found = 0
    
    for c in creatives:
        # Track framework usage
        framework = c.get("framework", "PAS")
        framework_counts[framework] = framework_counts.get(framework, 0) + 1
    
        # --- ENRICH WITH AI VISUAL/VIDEO ANALYSIS ---
        ai_hook = c.get("ai_hook_rating")
        ai_pacing = c.get("ai_pacing_rating")
        ai_score = c.get("ai_visual_score")
        
        visual_audit = {}
        
        if ai_score is not None:
            visual_audit["visual_score"] = ai_score
            
        if "audit" not in c:
            c["audit"] = {}
            
        # 1. First Priority: Use Specific Issues from the Vision LLM (Phase 1 & 2)
        specific_issues = c.get("specific_issues")
        design_issues = (c.get("visual_analysis") or {}).get("design_issues", [])
        
        # We will create a dynamic text audit instead of relying on the static template
        if specific_issues and isinstance(specific_issues, list) and len(specific_issues) > 0:
            first_issue = specific_issues[0]
            c["audit"]["issue"] = first_issue.get("issue", "Visual formatting issues detected.")
            c["audit"]["video_issue"] = first_issue.get("issue")
            frame = first_issue.get("frame", "")
            fix_text = first_issue.get("fix", "Adjust the visual design for better clarity.")
            if frame and frame != "N/A":
                c["audit"]["video_fix"] = f"[{frame}] {fix_text}"
                c["audit"]["what_to_change"] = f"[{frame}] {fix_text}"
            else:
                c["audit"]["video_fix"] = fix_text
                c["audit"]["what_to_change"] = fix_text
            issues_found += 1
            if audit_logger:
                audit_logger.log_processing_step(f"'{c.get('ad_name', 'Unknown')[:30]}' → Specific Video Issue: {c['audit']['issue'][:40]}...")

        elif design_issues and isinstance(design_issues, list) and len(design_issues) > 0:
            c["audit"]["issue"] = "Design and Layout Issues Detected"
            c["audit"]["what_to_change"] = design_issues[0]
            issues_found += 1
            if audit_logger:
                audit_logger.log_processing_step(f"'{c.get('ad_name', 'Unknown')[:30]}' → Specific Image Issue: {design_issues[0][:40]}...")
                
        else:
            # Fallback if no specific issues were found, but we still have a low hook or pacing
            if ai_hook == "Weak":
                c["audit"]["video_issue"] = "Weak video hook detected by AI"
                c["audit"]["video_fix"] = "Improve the first 3 seconds with motion, bold text, or a question."
                c["audit"]["issue"] = c["audit"]["video_issue"]
                c["audit"]["what_to_change"] = c["audit"]["video_fix"]
                issues_found += 1
            elif ai_pacing == "Slow":
                c["audit"]["pacing_issue"] = "Video pacing is too slow"
                c["audit"]["pacing_fix"] = "Cut unnecessary frames and speed up editing."
                c["audit"]["issue"] = c["audit"]["pacing_issue"]
                c["audit"]["what_to_change"] = c["audit"]["pacing_fix"]
                issues_found += 1
            else:
                # Completely healthy / no specific issues
                c["audit"]["issue"] = "The ad is visually solid."
                c["audit"]["what_to_change"] = "Continue monitoring performance. Test new audiences or offers."
        
        if ai_hook:
            visual_audit["hook_rating"] = ai_hook
        if ai_pacing:
            visual_audit["pacing_rating"] = ai_pacing
            
        if visual_audit:
            c["visual_audit"] = visual_audit
    
    # Update new state
    new_state["creatives"] = creatives
    
    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="audit_creatives",
            output_data={
                "creatives_audited": len(creatives),
                "issues_identified": issues_found,
                "frameworks_used": framework_counts
            },
            success=True
        )
    
    return new_state