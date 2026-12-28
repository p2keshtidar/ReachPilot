"""Accounts of the user, their LinkedIn contacts, and finds from other sites entered by hand."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from reachpilot.accounts import forget_contacts, read_contacts, save_contacts, save_mine
from reachpilot.api_desk import find_org, sender
from reachpilot.db import get_session
from reachpilot.finds import SOURCE, add_find, forget
from reachpilot.models import Campaign
from reachpilot.ui import show_settings

router = APIRouter()


@router.post("/settings/sites")
def put_sites(site: list[str] = Form([]), session: Session = Depends(get_session)) -> RedirectResponse:
    save_mine(session, site)
    return RedirectResponse("/settings?saved=sites#sites", 303)


@router.post("/settings/contacts", response_class=HTMLResponse)
async def put_contacts(request: Request, file: UploadFile = File(...), session: Session = Depends(get_session)):
    try:
        save_contacts(session, await run_in_threadpool(read_contacts, await file.read()))
    except ValueError as e:
        return show_settings(request, session, contacts_error=str(e))
    return RedirectResponse("/settings?saved=contacts#contacts", 303)


@router.delete("/api/known")
def delete_contacts(session: Session = Depends(get_session)) -> dict:
    forget_contacts(session)
    return {"status": "ok"}


class FindIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    name: str = Field("", max_length=120)
    firm: str = Field("", max_length=120)
    note: str = Field("", max_length=4000)
    due: date | Literal[""] = ""


@router.post("/api/campaigns/{campaign_id}/finds", status_code=201)
def post_find(campaign_id: int, data: FindIn, request: Request, session: Session = Depends(get_session)) -> dict:
    camp = session.get(Campaign, campaign_id)
    if camp is None or camp.mode == "audience":
        raise HTTPException(404, "Diese Suche gibt es nicht mehr.")
    try:
        due = data.due.isoformat() if data.due else ""
        org = add_find(session, camp, sender(request, session, camp), data.url, data.name, data.firm, data.note, due)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except LookupError as e:
        raise HTTPException(409, "Diesen Fund hast du schon eingetragen. Er steht unter „Deine Funde“.") from e
    return {"id": org.id, "name": org.name}


@router.delete("/api/orgs/{org_id}")
def delete_find(org_id: int, session: Session = Depends(get_session)) -> dict:
    org = find_org(session, org_id)
    if org.source != SOURCE:
        raise HTTPException(409, "Löschen lassen sich nur Funde, die du selbst eingetragen hast.")
    forget(session, org)
    return {"deleted": org_id}
