def outcome(session, member, outgoing, connected):
    if member == 'REJECTED': return 'REJECTED'
    if member == 'ALREADY_CONNECTED': return 'ANSWERED_ELSEWHERE'
    if session == 'CANCELLED': return 'CANCELLED'
    if not outgoing and member == 'MISSED': return 'MISSED'
    if session in ('EXPIRED','ALL_CONTACTS_UNREACHABLE'): return 'UNANSWERED' if outgoing else 'MISSED'
    if session == 'FAILED' or member == 'FAILED': return 'FAILED'
    if session == 'ENDED': return 'COMPLETED' if connected else 'ENDED_UNVERIFIED'
    return member if not outgoing else session
