from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from mailer.application.auth import SessionUser
from mailer.application.campaigns import campaigns_export, contacts_export

if TYPE_CHECKING:
    from mailer.web.app import AppDeps


def register_export_routes(
    router: APIRouter,
    deps: "AppDeps",
    require_client: Callable[[Request], SessionUser],
    csv_response: Callable[[str, str], Response],
) -> None:
    def contacts_csv_download(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        return csv_response(contacts_export(deps.campaigns), "contacts.csv")

    def campaigns_csv_download(
        request: Request,
        user: Annotated[SessionUser, Depends(require_client)],
    ) -> Response:
        return csv_response(campaigns_export(deps.campaigns), "campaigns.csv")

    router.add_api_route(
        "/export/contacts.csv",
        contacts_csv_download,
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )
    router.add_api_route(
        "/export/campaigns.csv",
        campaigns_csv_download,
        methods=["GET"],
        dependencies=[Depends(require_client)],
    )
