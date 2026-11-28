from apps.ai_services.extraction import canonical, negative_evidence


def compare(resume, job):
    findings = resume.extracted if resume.corrections is None else resume.corrections
    evidence_by_skill = {}
    assertions = set()
    for finding in findings:
        if finding["category"] not in {"technical_skills", "soft_skills", "tools_and_technologies"}:
            continue
        key = canonical(finding["value"])
        evidence = finding["evidence"]
        if evidence and not negative_evidence(evidence["quote"], finding["value"]):
            evidence_by_skill.setdefault(key, finding)
        elif finding["source"] == "user" and evidence is None:
            assertions.add(key)

    requirements = {}
    for finding in job.extracted:
        if finding["category"] in {"required_skills", "preferred_skills"}:
            key = canonical(finding["value"])
            if key not in requirements or finding["category"] == "required_skills":
                requirements[key] = finding

    matched_weight = total_weight = 0
    items, topics = [], []
    for key, requirement in requirements.items():
        weight = 2 if requirement["category"] == "required_skills" else 1
        evidence = evidence_by_skill.get(key)
        state = "matched" if evidence else "self_reported" if key in assertions else "not_evidenced"
        matched_weight += weight if evidence else 0
        total_weight += weight
        items.append(
            {
                "skill": requirement["value"],
                "priority": "required" if weight == 2 else "preferred",
                "state": state,
                "job_evidence": requirement["evidence"],
                "resume_evidence": evidence,
            }
        )
        if not evidence:
            topics.append(
                {
                    "skill": requirement["value"],
                    "topic": f"Review {requirement['value']} and prepare an example if relevant.",
                }
            )
    return {
        "algorithm": "literal-skill-alias-v1",
        "coverage_percent": round(100 * matched_weight / total_weight, 1) if total_weight else None,
        "items": items,
        "preparation_topics": topics,
        "experience_requirements": [
            item for item in job.extracted if item["category"] == "experience_requirements"
        ],
        "explanation": (
            "Coverage measures resume evidence for identified job skills. Required skills have "
            "weight 2 and preferred skills weight 1. Missing evidence calls for review. "
            "Experience requirements are shown separately without inferring years of proficiency."
        ),
    }
