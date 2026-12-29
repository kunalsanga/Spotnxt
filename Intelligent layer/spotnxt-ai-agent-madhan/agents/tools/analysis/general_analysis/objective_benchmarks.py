OBJECTIVE_BENCHMARKS = {
    "AWARENESS": {
        "kpis": {
            "cpm": {"good": "< $12", "average": "$12-$25", "poor": "> $25"},
            "reach": {"good": "> 50k", "average": "20k-50k", "poor": "< 20k"},
            "frequency": {"good": "1-3", "average": "3-6", "poor": "> 6"},
            "ctr": {"good": "> 0.5%", "average": "0.2-0.5%", "poor": "< 0.2%"}
        },
        "ignore_metrics": ["roas", "cpa", "conversions"],
        "weighted_metrics": {"cpm": 0.4, "reach": 0.4, "frequency": 0.2}
    },
    "CONSIDERATION": {
        "kpis": {
            "ctr": {"good": "> 2%", "average": "1-2%", "poor": "< 1%"},
            "cpc": {"good": "< $0.75", "average": "$0.75-$1.50", "poor": "> $1.50"},
            "clicks": {"good": "> 1000", "average": "500-1000", "poor": "< 500"},
            "engagement_rate": {"good": "> 3%", "average": "1-3%", "poor": "< 1%"}
        },
        "weighted_metrics": {"ctr": 0.4, "cpc": 0.3, "clicks": 0.3}
    },
    "CONVERSION": {
        "kpis": {
            "roas": {"good": "> 3.0", "average": "2.0-3.0", "poor": "< 2.0"},
            "cpa": {"good": "< $25", "average": "$25-$50", "poor": "> $50"},
            "conversion_rate": {"good": "> 3%", "average": "1-3%", "poor": "< 1%"},
            "ctr": {"good": "> 1.5%", "average": "0.8-1.5%", "poor": "< 0.8%"}
        },
        "critical_metrics": ["roas", "cpa"]
    }
}