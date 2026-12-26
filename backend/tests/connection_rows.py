"""Removing a test's MDM connection, with every row its sweeps made.

One copy, because a copy per file is how eleven files came to leave the same rows behind (#1352)."""

from __future__ import annotations

from sqlalchemy import delete, exists, select


async def remove_connections(db, *connection_ids: int) -> None:
    """Delete these connections and what hangs off them. The caller rolls back first and commits after.

    Plain DELETEs, not ORM cascades: cascading through `Device.apps` would lazy-load the collection, which under
    asyncio is MissingGreenlet and not a query. Spans, apertures, collections, departures and change rows cascade in
    the database.

    `app_catalog` is the tenant's, so no cascade reaches it. Every row whose build no remaining Mac carries goes, and
    not only the builds still installed here: a sweep that updated an app has already dropped the old build's install.
    """
    from app.models.schema import AppCatalogEntry, Device, DeviceExtensionAttribute, InstalledApp, MdmConnection, MdmSyncState

    devices = select(Device.id).where(Device.mdm_connection_id.in_(connection_ids))
    await db.execute(delete(InstalledApp).where(InstalledApp.device_id.in_(devices)))
    await db.execute(delete(DeviceExtensionAttribute).where(DeviceExtensionAttribute.device_id.in_(devices)))
    await db.execute(delete(Device).where(Device.mdm_connection_id.in_(connection_ids)))
    await db.execute(delete(MdmSyncState).where(MdmSyncState.mdm_connection_id.in_(connection_ids)))
    await db.execute(delete(MdmConnection).where(MdmConnection.id.in_(connection_ids)))
    await db.execute(delete(AppCatalogEntry).where(~exists().where(InstalledApp.version_hash == AppCatalogEntry.version_hash)))
