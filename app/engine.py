from __future__ import annotations
import re
from typing import Any


AUTO_REPLY_PATTERNS = [
    r"thank you for contacting",
    r"thanks for contacting",
    r"automated (assistant|message|reply)",
    r"we(?:'|’)ll get back",
    r"will get back to you",
    r"business hours",
    r"leave (?:a )?message",
    r"aapki jaankari ke liye",
    r"hamari team tak",
    r"currently unavailable",
]

STOP_PATTERNS = [
    r"\bstop\b",
    r"not interested",
    r"don't message",
    r"do not message",
    r"unsubscribe",
    r"no thanks",
]

YES_PATTERNS = [
    r"^\s*(yes|yeah|yep|ok|okay|sure|haan|ha|done|please do|go ahead)\b",
    r"\binterested\b",
]


def _name(merchant: dict) -> str:
    ident = merchant.get("identity", {})
    return ident.get("owner_first_name") or ident.get("name") or "there"


def _merchant_name(merchant: dict) -> str:
    return merchant.get("identity", {}).get("name") or "your business"


def _locality(merchant: dict) -> str:
    i = merchant.get("identity", {})
    return i.get("locality") or i.get("city") or ""


def _pct(v):
    try:
        return f"{abs(float(v)) * 100:.0f}%"
    except Exception:
        return None


def _money_offer(merchant: dict, category: dict) -> str | None:
    for offer in merchant.get("offers", []):
        if offer.get("status") == "active" and offer.get("title"):
            return offer["title"]

    for offer in category.get("offer_catalog", []):
        if offer.get("title"):
            return offer["title"]

    return None


def _find_digest(category: dict, trigger: dict) -> dict | None:
    p = trigger.get("payload", {})
    wanted = p.get("top_item_id")
    items = category.get("digest", [])

    if wanted:
        for item in items:
            if item.get("id") == wanted:
                return item

    top = p.get("top_item")
    if isinstance(top, dict):
        return top

    return items[0] if items else None


def _customer_name(customer: dict | None) -> str:
    return (
        (customer or {})
        .get("identity", {})
        .get("name")
        or "there"
    )
def _first(payload: dict, *keys, default=None):
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return value
    return default

def compose(
    category: dict,
    merchant: dict,
    trigger: dict,
    customer: dict | None = None,
) -> dict[str, Any]:

    kind = (trigger.get("kind") or "").lower()
    payload = trigger.get("payload", {})
    scope = trigger.get("scope", "merchant")

    person = _name(merchant)
    locality = _locality(merchant)
    perf = merchant.get("performance", {})
    signals = merchant.get("signals", [])
    offer = _money_offer(merchant, category)

    suppression = (
        trigger.get("suppression_key")
        or f"{kind}:{merchant.get('merchant_id', 'unknown')}"
    )

    send_as = (
        "merchant_on_behalf"
        if scope == "customer" or customer
        else "vera"
    )

    cta = "YES/STOP"
    rationale = ""

    # ============================================================
    # CUSTOMER-FACING FLOWS
    # ============================================================

    if send_as == "merchant_on_behalf":
        cust_dict = customer or {}
        cname = _customer_name(cust_dict)
        if cname == "there" and trigger.get("customer_id"):
            parts = trigger.get("customer_id").split("_")
            if len(parts) > 2:
                cname = parts[2].capitalize()
        
        person = cname

        services = cust_dict.get(
            "relationship", {}
        ).get("services_received", [])

        last_service = (
            services[-1]
            if services
            else "your last visit"
        )

        pref = cust_dict.get(
            "preferences", {}
        ).get("preferred_slots")

        if "appointment" in kind:
            when = (
                payload.get("appointment_time")
                or payload.get("appointment_at")
                or payload.get("date")
                or "tomorrow"
            )

            body = (
                f"Hi {cname}, a quick reminder from "
                f"{_merchant_name(merchant)} about your appointment "
                f"{when}."
            )

            if pref:
                body += (
                    f" Your usual preference is {pref}."
                )

            body += (
                " Reply YES to confirm or STOP to opt out."
            )

            rationale = (
                "Appointment reminder grounded in the supplied "
                "booking/customer preference context."
            )

        elif kind == "recall_due":
            service_due = payload.get("service_due", last_service).replace('_', ' ')
            due_date = payload.get("due_date")
            slots = payload.get("available_slots") or []

            body = f"Hi {cname}, {_merchant_name(merchant)} here. It's time for your {service_due}"
            if due_date:
                body += f", which is due on {due_date}."
            else:
                body += "."

            if slots:
                labels = [s.get("label") for s in slots[:2] if s.get("label")]
                if labels:
                    body += f" We have slots open on {', '.join(labels)}."

            body += " Reply YES to book one of these times, or STOP to opt out."

            rationale = "Customer recall reminder driven by service date and specific slots."

        elif kind == "wedding_package_followup":
            wedding = payload.get("wedding_date", "coming up")
            days = payload.get("days_to_wedding")
            trial = payload.get("trial_completed")
            next_step = payload.get("next_step_window_open")

            body = f"Hi {cname}, {_merchant_name(merchant)} here. With your wedding on {wedding} approaching"
            if days is not None:
                body += f" in {days} days"
            body += ", it's time to prepare."

            if trial:
                body += f" Since your trial on {trial}, we can now begin."

            if next_step:
                ns = next_step.replace('_', ' ')
                body += f" The window for your {ns} is now open."

            body += " Reply YES to schedule this step, or STOP to opt out."
            rationale = "Bridal follow up using timeline and specific next step."

        elif kind == "customer_lapsed_hard":
            days = payload.get("days_since_last_visit")
            focus = payload.get("previous_focus")
            months = payload.get("previous_membership_months")

            greet = f"Hi {cname}," if cname != "there" else "Hi,"
            body = f"{greet} {_merchant_name(merchant)} checking in. "
            if days is not None:
                body += f"It's been {days} days since we last saw you. "
                
            if months is not None and focus:
                body += f"After your {months} months focusing on {focus.replace('_', ' ')}, we want to make it easy to restart. "
            elif focus:
                body += f"Since you were focusing on {focus.replace('_', ' ')}, we want to make it easy to restart. "

            body += "Reply YES if you'd like to hear our recommended next step."
            cta = "YES/STOP"
            rationale = "Win-back leverages exact history and focus for personalized approach."

        elif kind == "trial_followup":
            trial_date = payload.get("trial_date")
            options = payload.get("next_session_options") or []

            greet = f"Hi {cname}," if cname != "there" else "Hi,"
            body = f"{greet} {_merchant_name(merchant)} here. We hope you enjoyed your trial on {trial_date}."

            if options:
                labels = [opt.get("label") for opt in options[:2] if opt.get("label")]
                if labels:
                    body += f" Our next available sessions are {', '.join(labels)}."

            body += " Reply YES to book your first regular session."
            cta = "YES/STOP"
            rationale = "Trial follow-up directly references trial date and offers specific next booking options."

        elif kind == "chronic_refill_due":
            molecules = payload.get("molecule_list") or []
            stock_out = payload.get("stock_runs_out_iso")

            body = (
                f"Hi {cname}, {_merchant_name(merchant)} here. "
                "Your regular refill is coming due."
            )

            if molecules:
                body += (
                    f" The refill list includes {', '.join(molecules)}."
                )

            if stock_out:
                body += f" The supplied stock-out time is {stock_out}."

            if payload.get("delivery_address_saved"):
                body += " Your saved delivery address is available."

            body += " Reply YES if you'd like us to help with the refill, or STOP to opt out."

            rationale = (
                "Refill reminder uses only the supplied medication list, "
                "stock-out timing, and delivery context."
            )

        else:
            body = (
                f"Hi {cname}, {_merchant_name(merchant)} here. "
                f"It may be time to follow up after {last_service}."
            )

            if pref:
                body += (
                    f" We can keep your usual {pref} preference in mind."
                )

            body += (
                " Want us to share available options? "
                "Reply YES or STOP."
            )

            rationale = (
                "Generic customer follow-up uses supplied relationship "
                "and preference data when no specialized trigger exists."
            )

        return {
            "body": body,
            "cta": cta,
            "send_as": send_as,
            "suppression_key": suppression,
            "rationale": rationale,
        }

    # ============================================================
    # MERCHANT-FACING FLOWS
    # ============================================================

    # ------------------------------------------------------------
    # RESEARCH / DIGEST
    # ------------------------------------------------------------

    if "research" in kind or "digest" in kind:

        item = _find_digest(category, trigger)

        if item:
            title = item.get(
                "title",
                "a new category update"
            )

            source = item.get("source")

            body = (
                f"{person}, one update worth a look: {title}."
            )

            if source:
                body += f" Source: {source}."

            body += (
                " Want me to turn this into a short "
                "customer-ready WhatsApp?"
            )

            cta = "open_ended"

            rationale = (
                "Uses the supplied research trigger and source, "
                "then offers one low-effort next step."
            )

        else:
            body = (
                f"{person}, there is a new "
                f"{category.get('slug', 'category')} update "
                "in your feed. Want a short customer-ready summary?"
            )

            cta = "open_ended"

            rationale = (
                "Research trigger handled conservatively because "
                "no detailed digest item was supplied."
            )

    # # ------------------------------------------------------------
    # # PROFILE VIEWS
    # # ------------------------------------------------------------

    # elif (
    #     "profile_view" in kind
    #     or "profile_views" in kind
    #     or ("profile" in kind and "view" in kind)
    # ):

    #     views = perf.get("views")
    #     window = perf.get("window_days", 30)

    #     if views is not None:
    #         body = (
    #             f"{person}, your profile received "
    #             f"{views} views in the last {window} days. "
    #         )
    #     else:
    #         body = (
    #             f"{person}, your profile is getting "
    #             "attention right now. "
    #         )

    #     if offer:
    #         body += (
    #             f"You already have {offer}. "
    #             "Want me to turn that attention into "
    #             "a focused customer message?"
    #         )
    #     else:
    #         body += (
    #             "Want me to suggest one focused action "
    #             "to convert that attention into customers?"
    #         )

    #     rationale = (
    #         "Profile-view trigger connects current visibility "
    #         "to a concrete conversion action instead of only "
    #         "reporting the metric."
    #     )

    # ------------------------------------------------------------
    # PERFORMANCE DIP
    # ------------------------------------------------------------

    elif kind in ("perf_dip", "seasonal_perf_dip"):

        metric = payload.get("metric")
        delta = payload.get("delta_pct")
        window = payload.get("window")
        baseline = payload.get("vs_baseline")

        if metric and delta is not None:
            body = f"{person}, your {metric} are down {abs(delta)}% over the last {window}"
            if baseline is not None:
                body += f" versus your usual {baseline}."
            else:
                body += "."
        else:
            body = f"{person}, your recent performance has softened."

        if kind == "seasonal_perf_dip":
            body += " This dip is seasonally expected."

        if offer:
            body += f" We can feature your existing {offer} to boost numbers."
            
        body += " Reply YES if you'd like me to draft a quick recovery campaign."
        cta = "YES/STOP"

        rationale = (
            "Performance intervention uses the trigger's supplied metric, "
            "change, time window, baseline, and seasonal context."
        )
    # ------------------------------------------------------------
    # PERFORMANCE SPIKE
    # ------------------------------------------------------------

    elif kind == "perf_spike":

        metric = payload.get("metric")
        delta = payload.get("delta_pct")
        window = payload.get("window")
        baseline = payload.get("vs_baseline")
        driver = payload.get("likely_driver")

        if metric and delta is not None:
            fact = f"{metric} are up {_pct(delta)}"
            if window:
                fact += f" over {window}"
        else:
            fact = "your recent performance is improving"

        body = f"{person}, {fact}."

        if baseline is not None:
            body += f" The supplied baseline is {baseline}."

        if driver:
            body += f" The likely driver is {driver.replace('_', ' ')}."

        body += " Want me to build on that momentum with one timely post?"

        rationale = (
            "Positive performance trigger uses the supplied metric, "
            "change, baseline, and likely driver."
        )

    # ------------------------------------------------------------
    # MILESTONE
    # ------------------------------------------------------------

    elif kind == "milestone_reached":
        metric = payload.get("metric", "milestone")
        now = payload.get("value_now")
        target = payload.get("milestone_value")
        imminent = payload.get("is_imminent")
        
        if imminent and target:
            body = f"{person}, you are at {now} {metric.replace('_', ' ')} and very close to the {target} milestone!"
        elif target:
            body = f"{person}, you hit the {target} {metric.replace('_', ' ')} milestone (currently at {now})!"
        else:
            body = f"{person}, you have reached {now} {metric.replace('_', ' ')}!"
            
        body += " Let's celebrate this. Reply YES if you'd like me to draft a thank-you post for your customers."
        cta = "YES/STOP"
        rationale = "Milestone uses explicit specific metric and values."
    # ------------------------------------------------------------
    # FESTIVAL / SEASONAL
    # ------------------------------------------------------------

    elif kind == "festival_upcoming":
        event = payload.get("festival") or payload.get("event") or payload.get("name") or "A festival"
        date = payload.get("date")
        days = payload.get("days_until")
        cats = payload.get("category_relevance") or []
        
        body = f"{person}, {event} is on {date}, which is in {days} days."
        
        cat_name = category.get("name", "your business")
        if category.get("slug") in cats or not cats:
            body += f" This is highly relevant for {cat_name}."
            
        if offer:
            body += f" We can feature your {offer}."
            
        body += " Reply YES if you want me to draft a timely campaign."
        cta = "YES/STOP"
        rationale = "Festival uses specific date, days, and relevance."

    # ------------------------------------------------------------
    # WEATHER
    # ------------------------------------------------------------

    elif "weather" in kind:

        temp = (
            payload.get("temperature_c")
            or payload.get("temperature")
        )

        condition = (
            payload.get("condition")
            or payload.get("headline")
            or "today's weather"
        )

        anchor = (
            f"{temp}°C"
            if temp is not None
            else condition
        )

        body = (
            f"{person}, {anchor} could change "
            "customer demand today."
        )

        if offer:
            body += (
                " Want me to draft one relevant "
                "same-day message using your current offer?"
            )
        else:
            body += (
                " Want me to draft one relevant "
                "same-day message?"
            )

        rationale = (
            "Weather trigger is used as the why-now anchor "
            "without making unsupported demand claims."
        )

    # ------------------------------------------------------------
    # REVIEW THEME
    # ------------------------------------------------------------

    elif kind == "review_theme_emerged":

        theme = payload.get("theme") or "a repeated review theme"
        count = payload.get("occurrences_30d")
        trend = payload.get("trend")

        body = f"{person}, recent reviews are flagging {theme.replace('_', ' ')}."

        if count is not None:
            body += f" It appeared {count} times in the last 30 days."

        if trend:
            body += f" The trend is {trend}."

        body += " Want me to draft a response and one operational follow-up?"

        rationale = (
            "Review intervention uses the supplied theme, occurrence count, "
            "and trend."
        )
    # ------------------------------------------------------------
    # COMPETITOR
    # ------------------------------------------------------------

    elif "competitor" in kind:
        name = payload.get("competitor_name", "A competitor")
        dist = payload.get("distance_km")
        offer_comp = payload.get("their_offer")
        opened = payload.get("opened_date")
        
        body = f"{person}, {name} opened"
        if opened:
            body += f" on {opened}"
        if dist is not None:
            body += f", just {dist} km away."
        else:
            body += " nearby."
            
        if offer_comp:
            body += f" They are promoting '{offer_comp}'."
            
        body += f" Want me to draft a quick message highlighting {_merchant_name(merchant)}'s strengths to counter?"
        cta = "open_ended"
        rationale = "Competitor trigger uses specifics like name, distance, date and offer."

    # ------------------------------------------------------------
    # DORMANT / SCHEDULED
    # ------------------------------------------------------------

    elif (
        "dormant" in kind
        or "scheduled_recurring" in kind
    ):
        last_topic = payload.get("last_topic")
        days_dormant = payload.get("days_since_last_merchant_message")

        body = f"{person}, it's been a while since we chatted."
        
        if last_topic and days_dormant:
            body = f"{person}, it's been {days_dormant} days since we last discussed your {last_topic.replace('_', ' ')}."
            
        body += " Should we set up a quick 5-minute review to see if we can optimize things this week?"
        cta = "YES/STOP"

        rationale = (
            "Re-engagement uses an existing merchant signal "
            "and curiosity rather than a generic discount."
        )
        # ------------------------------------------------------------
    # REGULATION CHANGE
    # ------------------------------------------------------------

    elif kind == "regulation_change":

        deadline = payload.get("deadline_iso")
        item_id = payload.get("top_item_id")

        body = (
            f"{person}, there's a compliance update relevant to "
            f"{category.get('slug', 'your category')}."
        )

        if item_id:
            body += f" The update is {item_id.replace('_', ' ')}."

        if deadline:
            body += f" The supplied deadline is {deadline}."

        body += " Want me to turn this into a short action checklist?"

        cta = "open_ended"

        rationale = (
            "Regulation trigger uses the supplied compliance item "
            "and deadline and offers a concrete follow-up."
        )


    # ------------------------------------------------------------
    # RENEWAL
    # ------------------------------------------------------------

    elif kind == "renewal_due":

        days = payload.get("days_remaining")
        plan = payload.get("plan")
        amount = payload.get("renewal_amount")

        body = f"{person}, your"

        if plan:
            body += f" {plan}"

        body += " renewal is coming up."

        if days is not None:
            body += f" You have {days} days remaining."

        if amount is not None:
            body += f" The supplied renewal amount is ₹{amount}."

        body += " Want me to help you review the renewal details?"

        cta = "open_ended"

        rationale = (
            "Renewal message uses the supplied plan, remaining days, "
            "and renewal amount."
        )


    # ------------------------------------------------------------
    # CURIOUS ASK
    # ------------------------------------------------------------

    elif kind == "curious_ask_due":
        ask = payload.get("ask_template")
        last = payload.get("last_ask_at")
        
        body = f"{person},"
        if last:
            body += f" regarding your question on {last}:"
        else:
            body += " regarding your recent question:"
            
        if ask:
            if ask == "what_service_in_demand_this_week":
                topic = "which services are in demand this week"
            else:
                topic = ask.replace('_', ' ')
            body += f" I've gathered insights on {topic}. Reply YES if you'd like me to prepare a tailored recommendation for you."
        else:
            body += " I have an update. Reply YES if you'd like to hear it."
            
        cta = "YES/STOP"
        rationale = "Directly addresses the merchant's prior question with a clear next step."


    # ------------------------------------------------------------
    # WINBACK ELIGIBILITY
    # ------------------------------------------------------------

    elif kind == "winback_eligible":

        days = payload.get("days_since_expiry")
        dip = payload.get("perf_dip_pct")
        lapsed = payload.get("lapsed_customers_added_since_expiry")

        body = f"{person}, your win-back opportunity is active."

        if days is not None:
            body += f" It's been {days} days since expiry."

        if lapsed is not None:
            body += f" {lapsed} lapsed customers have been added to the eligible pool."

        if dip is not None:
            body += f" Performance is down {_pct(dip)}."

        body += " Want me to draft one focused win-back message?"

        rationale = (
            "Win-back message uses the supplied expiry timing, "
            "eligible customer count, and performance change."
        )


    # ------------------------------------------------------------
    # IPL MATCH
    # ------------------------------------------------------------

    elif kind == "ipl_match_today":
        match = payload.get("match", "today's match")
        venue = payload.get("venue")
        city = payload.get("city")
        iso = payload.get("match_time_iso", "")
        weeknight = payload.get("is_weeknight")
        
        time_str = iso.split("T")[1][:5] if "T" in iso else iso
        
        body = f"{person}, the {match} match"
        if venue and city:
            body += f" at {venue} in {city}"
        
        body += " is today"
        if time_str:
            body += f" at {time_str}."
        else:
            body += "."
            
        if weeknight:
            body += " Weeknight matches usually drive good delivery orders."
            
        body += " Reply YES if you'd like me to draft a quick promotion to capture this demand."
        cta = "YES/STOP"
        rationale = "IPL trigger uses specifics like match, venue, and time, without exposing raw ISO string."


    # ------------------------------------------------------------
    # ACTIVE PLANNING INTENT
    # ------------------------------------------------------------

    elif kind == "active_planning_intent":

        topic = payload.get("intent_topic")
        merchant_message = payload.get("merchant_last_message")

        body = f"{person}, you were planning "

        if topic:
            body += f"{topic.replace('_', ' ')}."
        else:
            body += "a new business initiative."

        if merchant_message:
            body += f' You last said: "{merchant_message}"'

        body += " Want me to turn that idea into a concrete first draft?"

        cta = "open_ended"

        rationale = (
            "Planning trigger continues the merchant's existing intent "
            "using the supplied topic and last message."
        )


    # ------------------------------------------------------------
    # SUPPLY ALERT
    # ------------------------------------------------------------

    elif kind == "supply_alert":

        molecule = payload.get("molecule")
        batches = payload.get("affected_batches") or []
        manufacturer = payload.get("manufacturer")

        body = f"{person}, there's a supply alert for {molecule or 'an item'}."

        if batches:
            body += f" Affected batches: {', '.join(batches)}."

        if manufacturer:
            body += f" Manufacturer listed in the alert: {manufacturer}."

        body += " Please review the supplied alert details before taking action."

        cta = "open_ended"

        rationale = (
            "Supply alert is surfaced using the supplied molecule, "
            "affected batches, and manufacturer."
        )


    # ------------------------------------------------------------
    # CATEGORY SEASONAL
    # ------------------------------------------------------------

    elif kind == "category_seasonal":

        season = payload.get("season")
        trends = payload.get("trends") or []

        body = f"{person}, the supplied category signal is for {season or 'the current season'}."

        if trends:
            readable_trends = [
                trend.replace("_", " ")
                for trend in trends[:3]
            ]
            body += f" Key demand signals include {', '.join(readable_trends)}."

        if payload.get("shelf_action_recommended"):
            body += " A shelf action is recommended by the supplied signal."

        body += " Want me to turn this into a focused action plan?"

        cta = "open_ended"

        rationale = (
            "Seasonal category message uses only the supplied demand "
            "signals and recommended shelf action."
        )


    # ------------------------------------------------------------
    # GBP UNVERIFIED
    # ------------------------------------------------------------

    elif kind == "gbp_unverified":

        verified = payload.get("verified")
        path = payload.get("verification_path")

        body = f"{person}, your business profile is currently unverified."

        if verified is True:
            body = f"{person}, the supplied profile status is verified."
        elif path:
            body += f" The supplied verification path is {path.replace('_', ' ')}."

        body += " Want me to walk you through the next verification step?"

        cta = "open_ended"

        rationale = (
            "Profile verification message uses the supplied status "
            "and verification path."
        )


    # ------------------------------------------------------------
    # CDE OPPORTUNITY
    # ------------------------------------------------------------

    elif kind == "cde_opportunity":
        credits = payload.get("credits")
        fee = payload.get("fee")
        item_id = payload.get("digest_item_id", "")
        
        event_name = " ".join([w for w in item_id.split("_") if w and not w.startswith("d") and not w.startswith("2026") and not w.startswith("W")])
        if not event_name:
            event_name = "continuing education event"
            
        body = f"{person}, there is an upcoming {event_name}."
        if credits is not None:
            body += f" It offers {credits} CDE credits"
            if fee:
                body += f" and is {fee.replace('_', ' ')}."
            else:
                body += "."
                
        body += " Reply YES if you'd like me to send the registration link."
        cta = "YES/STOP"
        rationale = "CDE opportunity presented professionally, converting internal ID to readable event name."

    # ------------------------------------------------------------
    # GENERIC FALLBACK
    # ------------------------------------------------------------

    else:

        body = (
            f"{person}, I have a trigger related to "
            f"{kind.replace('_', ' ')}."
        )

        if offer:
            body += (
                f" Your existing {offer} may be relevant."
            )

        body += (
            " Want me to suggest one specific next action?"
        )

        cta = "open_ended"

        rationale = (
            "Fallback identifies the supplied trigger kind without "
            "inventing a performance metric or unrelated fact."
        )

    return {
        "body": body,
        "cta": cta,
        "send_as": send_as,
        "suppression_key": suppression,
        "rationale": rationale,
    }


def is_auto_reply(message: str) -> bool:
    m = message.lower().strip()
    return any(
        re.search(p, m)
        for p in AUTO_REPLY_PATTERNS
    )


def respond(
    message: str,
    conversation: dict,
    merchant: dict,
) -> dict:

    m = message.strip()
    low = m.lower()

    # ============================================================
    # STOP / OPT OUT
    # ============================================================

    if any(
        re.search(p, low)
        for p in STOP_PATTERNS
    ):
        return {
            "action": "end",
            "rationale": (
                "Merchant/customer explicitly declined "
                "or opted out."
            ),
        }

    # ============================================================
    # AUTOMATED REPLY
    # ============================================================

    if is_auto_reply(m):

        count = (
            conversation.get("auto_reply_count", 0)
            + 1
        )

        conversation["auto_reply_count"] = count

        if count >= 2:
            return {
                "action": "end",
                "rationale": (
                    "Repeated automated reply detected; "
                    "ending to avoid bot-to-bot loops."
                ),
            }

        return {
            "action": "wait",
            "wait_seconds": 1800,
            "rationale": (
                "Likely WhatsApp Business auto-reply detected; "
                "backing off instead of burning turns."
            ),
        }

    # ============================================================
    # YES / ACCEPTANCE
    # ============================================================

    if any(
        re.search(p, low)
        for p in YES_PATTERNS
    ):

        prior = conversation.get(
            "last_body",
            "",
        )

        return {
            "action": "send",
            "body": (
                "Great — I’ll continue with the option "
                "you accepted. I’ll keep it based only "
                "on the business details already shared here. "
                "If you want a different direction, tell me "
                "what to change."
            ),
            "cta": "open_ended",
            "rationale": (
                "Merchant accepted the prior proposal; "
                "preserve intent and continue instead of "
                "re-qualifying."
            ),
        }

    # ============================================================
    # QUESTIONS / CURVEBALLS
    # ============================================================

    if (
        "?" in m
        or any(
            w in low
            for w in [
                "how",
                "what",
                "why",
                "when",
                "price",
                "cost",
            ]
        )
    ):

        return {
            "action": "send",
            "body": (
                "I can help with that. I’ll use the "
                "business context already available and "
                "avoid guessing any missing detail. "
                "Which part would you like me to handle first?"
            ),
            "cta": "open_ended",
            "rationale": (
                "Curveball/question detected; answer "
                "conservatively and preserve the current conversation."
            ),
        }

    # ============================================================
    # AMBIGUOUS REPLY
    # ============================================================

    return {
        "action": "send",
        "body": (
            "Got it. I’ll keep this tied to the current request. "
            "Reply YES if you want me to proceed, or STOP if "
            "you’d rather end here."
        ),
        "cta": "YES/STOP",
        "rationale": (
            "Ambiguous reply handled with a low-friction "
            "clarification rather than changing intent."
        ),
    }