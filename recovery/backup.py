import shutil
from pathlib import Path


def snapshot_press_database(database_path, backup_directory, batch):
    """启用试印后、首张背压前保存一次印台库。"""
    database_path = Path(database_path)
    backup_directory = Path(backup_directory)
    backup_directory.mkdir(parents=True, exist_ok=True)
    backup_path = backup_directory / f'press-{batch}.sqlite3'
    # SQLite 在无连接持有写事务时复制文件即可得到完整快照。
    shutil.copy2(database_path, backup_path)
    return backup_path


def replace_press_database(database_path, backup_path, ledger, batch):
    """停机期间用备份替换印台库，每批只允许一次。"""
    entry = ledger.require(batch)
    if entry.restored:
        raise RuntimeError('press database backup can only be applied once')
    database_path = Path(database_path)
    remove_wal_sidecars(database_path)
    shutil.copy2(Path(backup_path), database_path)
    ledger.mark_restored(batch)
    return entry


def remove_wal_sidecars(database_path):
    for suffix in ('-wal', '-shm'):
        sidecar = Path(str(database_path) + suffix)
        if sidecar.exists():
            sidecar.unlink()
