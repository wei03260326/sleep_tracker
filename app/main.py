# app/main.py
# -*- coding: utf-8 -*-
from datetime import datetime, timedelta, date, time
import os
from typing import Optional, List

from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field as PydField
from sqlmodel import SQLModel, Field, select, Session, create_engine, col
from dotenv import load_dotenv

# 讀取 .env（根目錄）
load_dotenv()
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALG = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./app.db")

# DB 與密碼雜湊設定
engine = create_engine(DATABASE_URL, echo=False)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

# ------------ 資料表 ------------
class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email: EmailStr = Field(index=True)  # 我們程式內保證唯一
    password_hash: str
    created_at: datetime = Field(default_factory=datetime.utcnow)

class SleepEntry(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    # 方便查詢用的日期（以入睡那天計）
    the_date: date = Field(index=True)
    asleep_at: datetime
    wake_at: datetime
    duration_minutes: int
    quality: Optional[int] = Field(default=None)  # 1~5
    note: Optional[str] = Field(default=None, max_length=500)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

# ------------ 請求/回應模型 ------------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: int
    email: EmailStr
    created_at: datetime

class SleepCreate(BaseModel):
    # 前端傳日期與時間，後端組成 datetime
    the_date: date
    asleep_time: time
    wake_time: time
    quality: Optional[int] = PydField(default=None, ge=1, le=5)
    note: Optional[str] = None

class SleepUpdate(BaseModel):
    the_date: Optional[date] = None
    asleep_time: Optional[time] = None
    wake_time: Optional[time] = None
    quality: Optional[int] = PydField(default=None, ge=1, le=5)
    note: Optional[str] = None

class SleepOut(BaseModel):
    id: int
    the_date: date
    asleep_at: datetime
    wake_at: datetime
    duration_minutes: int
    quality: Optional[int]
    note: Optional[str]

class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"

# ------------ 工具 ------------
def create_db_and_tables():
    SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as session:
        yield session

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)

def create_access_token(data: dict, expires_minutes: int = JWT_EXPIRE_MINUTES) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALG)

def _calc_duration_minutes(asleep_at: datetime, wake_at: datetime) -> int:
    if wake_at < asleep_at:
        # 隔天醒來
        wake_at = wake_at + timedelta(days=1)
    return int((wake_at - asleep_at).total_seconds() // 60)

def get_current_user(token: str = Depends(oauth2_scheme), session: Session = Depends(get_session)) -> User:
    cred_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        user_id: int = int(payload.get("sub"))
        if user_id is None:
            raise cred_exc
    except JWTError:
        raise cred_exc

    user = session.get(User, user_id)
    if not user:
        raise cred_exc
    return user

# ------------ FastAPI ------------
app = FastAPI(title="Sleep Tracker API", version="0.1.0")

# 允許本機 / Streamlit 呼叫
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 如果要上線可收緊
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def on_startup():
    create_db_and_tables()

# ---- Auth ----
@app.post("/register", response_model=UserOut, status_code=201)
def register(data: RegisterIn, session: Session = Depends(get_session)):
    existed = session.exec(select(User).where(User.email == data.email)).first()
    if existed:
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=data.email, password_hash=hash_password(data.password))
    session.add(user)
    session.commit()
    session.refresh(user)
    return UserOut(id=user.id, email=user.email, created_at=user.created_at)

@app.post("/login", response_model=TokenOut)
def login(form: OAuth2PasswordRequestForm = Depends(), session: Session = Depends(get_session)):
    # OAuth2PasswordRequestForm 接 username/password
    user = session.exec(select(User).where(User.email == form.username)).first()
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    token = create_access_token({"sub": str(user.id)})
    return TokenOut(access_token=token)

@app.get("/me", response_model=UserOut)
def me(current: User = Depends(get_current_user)):
    return UserOut(id=current.id, email=current.email, created_at=current.created_at)

# ---- Sleep CRUD ----
@app.get("/sleep", response_model=List[SleepOut])
def list_sleep(current: User = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.exec(
        select(SleepEntry).where(SleepEntry.user_id == current.id).order_by(SleepEntry.the_date.desc(), SleepEntry.id.desc())
    ).all()
    return [
        SleepOut(
            id=r.id, the_date=r.the_date, asleep_at=r.asleep_at, wake_at=r.wake_at,
            duration_minutes=r.duration_minutes, quality=r.quality, note=r.note
        ) for r in rows
    ]

@app.post("/sleep", response_model=SleepOut, status_code=201)
def create_sleep(payload: SleepCreate, current: User = Depends(get_current_user), session: Session = Depends(get_session)):
    asleep_at = datetime.combine(payload.the_date, payload.asleep_time)
    wake_at = datetime.combine(payload.the_date, payload.wake_time)
    dur = _calc_duration_minutes(asleep_at, wake_at)
    row = SleepEntry(
        user_id=current.id, the_date=payload.the_date,
        asleep_at=asleep_at, wake_at=wake_at, duration_minutes=dur,
        quality=payload.quality, note=payload.note, updated_at=datetime.utcnow()
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return SleepOut(
        id=row.id, the_date=row.the_date, asleep_at=row.asleep_at, wake_at=row.wake_at,
        duration_minutes=row.duration_minutes, quality=row.quality, note=row.note
    )

@app.put("/sleep/{sleep_id}", response_model=SleepOut)
def update_sleep(sleep_id: int, payload: SleepUpdate, current: User = Depends(get_current_user), session: Session = Depends(get_session)):
    row = session.get(SleepEntry, sleep_id)
    if not row or row.user_id != current.id:
        raise HTTPException(status_code=404, detail="Record not found")

    # 更新欄位
    the_date = payload.the_date if payload.the_date else row.the_date
    asleep_time = payload.asleep_time if payload.asleep_time else row.asleep_at.time()
    wake_time = payload.wake_time if payload.wake_time else row.wake_at.time()
    asleep_at = datetime.combine(the_date, asleep_time)
    wake_at = datetime.combine(the_date, wake_time)

    row.the_date = the_date
    row.asleep_at = asleep_at
    row.wake_at = wake_at
    row.duration_minutes = _calc_duration_minutes(asleep_at, wake_at)
    if payload.quality is not None:
        row.quality = payload.quality
    if payload.note is not None:
        row.note = payload.note
    row.updated_at = datetime.utcnow()

    session.add(row)
    session.commit()
    session.refresh(row)
    return SleepOut(
        id=row.id, the_date=row.the_date, asleep_at=row.asleep_at, wake_at=row.wake_at,
        duration_minutes=row.duration_minutes, quality=row.quality, note=row.note
    )

@app.delete("/sleep/{sleep_id}", status_code=204)
def delete_sleep(sleep_id: int, current: User = Depends(get_current_user), session: Session = Depends(get_session)):
    row = session.get(SleepEntry, sleep_id)
    if not row or row.user_id != current.id:
        raise HTTPException(status_code=404, detail="Record not found")
    session.delete(row)
    session.commit()
    return
