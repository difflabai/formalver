fn proof(..) {
    Some(self.proof_for(self.approval.as_ref()?))
}

fn proof_for(..) {
    ApprovalProof {
        approval_index: approval.approval_index,
        request_id: self.id,
        action: self.action.clone(),
        agent_account_id: self.agent_account_id.clone(),
        agent_key: self.agent_key.clone(),
        agent_registration_id: self.agent_registration_id,
        requested_at: self.requested_at,
        approver_account_id: approval.approver_account_id.clone(),
        approver_key: approval.approver_key.clone(),
        approver_registration_id: approval.approver_registration_id,
        approved_at: approval.approved_at,
    }
}

fn add_principal(..) {
    if caller != store.owner() {
        return Err(ApprovalError::NotOwner);
    }
    if store.principal(&key).is_some() {
        return Err(ApprovalError::KeyAlreadyRegistered);
    }
    let registration_id = store.registration_count();
    if registration_id == u64::MAX {
        return Err(ApprovalError::LogFull);
    }
    let principal = Principal {
        account_id,
        role,
        registration_id,
        active_from: store.request_count(),
        pending: 0,
    };
    store.increment_registration_count();
    store.insert_principal(key, principal.clone());
    Ok(principal)
}

fn revoke_key(..) {
    if caller != store.owner() {
        return Err(ApprovalError::NotOwner);
    }
    let removed = store.remove_principal(key).ok_or(ApprovalError::KeyNotRegistered)?;
    store.insert_revocation(removed.registration_id, now);
    Ok(removed)
}

fn authenticate(..) {
    if caller.predecessor != caller.signer {
        return Err(ApprovalError::IndirectCall);
    }
    let principal = store.principal(&caller.signer_key).ok_or(ApprovalError::UnknownKey)?;
    if principal.role != role {
        return Err(ApprovalError::WrongRole);
    }
    if principal.account_id != caller.signer {
        return Err(ApprovalError::KeyAccountMismatch);
    }
    Ok(principal)
}

fn live_agent_registration(..) {
    store.principal(&request.agent_key).filter(|p| p.role == Role::Agent && p.account_id == request.agent_account_id && p.active_from <= request.id)
}

fn request_action(..) {
    let mut principal = authenticate(store, caller, Role::Agent)?;
    if action.is_empty() {
        return Err(ApprovalError::EmptyAction);
    }
    if action.len() > MAX_ACTION_LEN {
        return Err(ApprovalError::ActionTooLong);
    }
    if principal.pending >= MAX_PENDING_PER_KEY {
        return Err(ApprovalError::TooManyPending);
    }
    let id = store.request_count();
    if id == u64::MAX {
        return Err(ApprovalError::LogFull);
    }
    let request = ActionRequest {
        id,
        agent_account_id: caller.signer.clone(),
        agent_key: caller.signer_key.clone(),
        agent_registration_id: principal.registration_id,
        action,
        requested_at: now,
        approval: None,
        rejection: None,
    };
    principal.pending += 1;
    store.insert_principal(caller.signer_key.clone(), principal);
    store.push_request(request.clone());
    Ok(request)
}

fn approve(..) {
    let approver = authenticate(store, caller, Role::Approver)?;
    let mut request = store.request(request_id).ok_or(ApprovalError::RequestNotFound)?;
    if request.approval.is_some() {
        return Err(ApprovalError::AlreadyApproved);
    }
    if request.rejection.is_some() {
        return Err(ApprovalError::AlreadyRejected);
    }
    let mut agent = live_agent_registration(store, &request).ok_or(ApprovalError::AgentRevoked)?;
    if request.action != action {
        return Err(ApprovalError::ActionMismatch);
    }
    if caller.signer == request.agent_account_id {
        return Err(ApprovalError::SelfApproval);
    }
    let approval_index = store.approval_count();
    if approval_index == u64::MAX {
        return Err(ApprovalError::LogFull);
    }
    let approval = Approval {
        approval_index,
        approver_account_id: approver.account_id,
        approver_key: caller.signer_key.clone(),
        approver_registration_id: approver.registration_id,
        approved_at: now,
    };
    let proof = request.proof_for(&approval);
    request.approval = Some(approval);
    agent.pending = agent.pending.saturating_sub(1);
    store.insert_principal(request.agent_key.clone(), agent);
    store.replace_request(request);
    store.push_approval(request_id);
    Ok(proof)
}

fn reject(..) {
    let approver = authenticate(store, caller, Role::Approver)?;
    let mut request = store.request(request_id).ok_or(ApprovalError::RequestNotFound)?;
    if request.approval.is_some() {
        return Err(ApprovalError::AlreadyApproved);
    }
    if request.rejection.is_some() {
        return Err(ApprovalError::AlreadyRejected);
    }
    let mut agent = live_agent_registration(store, &request).ok_or(ApprovalError::AgentRevoked)?;
    if caller.signer == request.agent_account_id {
        return Err(ApprovalError::SelfApproval);
    }
    request.rejection = Some(Rejection {
        approver_account_id: approver.account_id,
        approver_key: caller.signer_key.clone(),
        approver_registration_id: approver.registration_id,
        rejected_at: now,
    });
    agent.pending = agent.pending.saturating_sub(1);
    store.insert_principal(request.agent_key.clone(), agent);
    store.replace_request(request.clone());
    Ok(request)
}

fn request_status(..) {
    Some(status_of(store, &store.request(request_id)?))
}

fn status_of(..) {
    if request.approval.is_some() {
        RequestStatus::Approved
    } else if request.rejection.is_some() {
        RequestStatus::Rejected
    } else if live_agent_registration(store, request).is_some() {
        RequestStatus::Pending
    } else {
        RequestStatus::Void
    }
}

fn proof_revocations(..) {
    ProofRevocations {
        agent: store.revocation(proof.agent_registration_id),
        approver: store.revocation(proof.approver_registration_id),
    }
}

fn approval(..) {
    store.request(request_id)?.proof()
}

fn approvals(..) {
    let end = from_index.saturating_add(limit.min(MAX_PAGE_SIZE)).min(store.approval_count());
    let mut out = Vec::new();
    let mut i = from_index;
    loop {
        let mut found = None;
        while found.is_none() && i < end {
            if let Some(id) = store.approved_request_id(i) {
                found = approval(store, id);
            }
            i += 1;
        }
        match found {
            Some(p) => out.push(p),
            None => break,
        }
    }
    out
}

