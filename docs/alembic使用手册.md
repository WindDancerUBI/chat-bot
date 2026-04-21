# 使用Alembic表迁移实现数据库表同步

## 1. ORM 与数据库表的关系

首先，我们先来介绍下什么是 ORM，ORM 全称是 Object-Relational Mapping，也就是 **对象关系映射**，

其核心思想也非常简单：让我们用操作对象（Object）的方式，来间接地操作关系型数据库（Relational Database），ORM 的特点如下：

- 一个 Python 类 (Class) -> 对应数据库中的一张表 (Table)
- 类的一个实例/对象 (Instance/Object) -> 对应表中的一行数据 (Row)
- 对象的一个属性 (Attribute) -> 对应行中的一个字段/列 (Column)

这样做的好处也非常明显：

1. 代码更Pythonic：你只需要跟熟悉的 Python 类和对象打交道，而不需要在代码里拼接丑陋的 SQL字符串。
2. 开发效率高：ORM 帮你处理了很多底层的数据库交互细节。
3. 数据库无关性：理论上，你的 ORM 代码可以无缝地从 PostgreSQL 迁移到 MySQL，只需要修改连接字符串。
4. 享受IDE的便利：对模型属性的访问有完美的自动补全和类型检查。

在前面的课时中，我们其实已经创建了一个“声明式基类 (Declarative Base)”。我们所有的模型类，都将

继承自这个基类。它就像一个“族谱”的起点，SQLAlchemy 通过它来追踪所有需要映射到数据库的模型，代码如下：

```python
from sqlalchemy.orm import declarative_base

# 定义基础ORM类，让所有模型都继承这个类
Base = declarative_base()
```

这个基类就是我们所有 ORM 类的“祖先”，后续所有的 ORM 只要继承 Base，就可以被追踪。例如可以创建一个user表

```python
from datetime import UTC, datetime
from typing import Optional
import uuid
from sqlalchemy import UUID, DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base
from pydantic import EmailStr


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="用户ID",
    )

    name: Mapped[str] = mapped_column(
        String(10), nullable=False, unique=True, comment="用户名"
    )

    email: Mapped[EmailStr] = mapped_column(
        String(50), nullable=False, unique=True, comment="邮箱"
    )

    email_verified: Mapped[bool] = mapped_column(
        nullable=False, default=False, comment="邮箱是否已验证"
    )

    password: Mapped[str] = mapped_column(String(255), nullable=False, comment="密码")

    image: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="用户头像"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        # CURRENT_TIMESTAMP(0)只精确到秒
        server_default=text("CURRENT_TIMESTAMP(0)"),
        comment="创建时间",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        onupdate=lambda: datetime.now(UTC),
        server_default=text("CURRENT_TIMESTAMP(0)"),
        comment="更新时间",
    )

```

现在，我们已经用纯 Python 代码，清晰地“画”出了 users 表的完整设计蓝图！但是，这还只是存在于我们代码中的“蓝图”，数据库里还什么都没有。如何将这份“蓝图”变成数据库里真实的表呢？ 这就是Alembic 登场的时刻了！

## 2. 为什么不能用 create_all()?

在 SQLAlchemy 中，我们可以使用 Base.metadata.create_all(engine) 这个函数来创建表，它的行为是“如果表不存在，就创建它”。这看起来很方便，但存在几个致命的问题：

1. 无法处理变更：如果你在 Demo 模型中增加了一个 email 字段，create_all 不会自动在已存在的demos 表中添加 email 列。它只会创建新表，不会修改旧表。
2. 数据丢失风险：为了更新表结构，你唯一的办法就是先 drop_all()（删掉所有表），再create_all()。这意味着你数据库里所有的数据都会丢失！
3. 无法回滚：如果你的一次模型变更引入了 Bug，你想回退到上一个版本，create_all 完全无能为力。
4. 团队协作噩梦：你改了模型，同事也改了模型，你们的数据库表结构很快就会变得不一致，没有人知道“正确”的版本是什么。

Alembic 就是为了解决以上所有问题而生的。 它的核心思想，借鉴了 Git：将数据库的每一次结构变更，都记录在一个个“迁移脚本”中，形成一个清晰的版本历史。

## 3. Alembic 快速上手：初始化与配置

Alembic 需要一个数据库驱动程序来连接数据库。因为我们的 FastAPI 应用是异步的，所以我们选择asyncpg，但是在 alembic 中，交互是同步的，所以我们需要安装两个库，一个是 **alembic** 本身，一个是 postgres 的同步库 **psycopg2-binary**，使用如下命令安装：

`uv add alembic psycopg2-binary`

安装好命令后，在项目中我们就可以使用 **alembic** 这个命令了，首先在项目根目录下执行以下命令，初始化 **alembic** 环境：

`uv run alembic init alembic`

这个命令会为你创建一个 alembic 文件夹和一个 alembic.ini 配置文件。

alembic.ini: Alembic 的主配置文件，我们主要需要修改数据库连接地址。

alembic/env.py: Alembic 的环境配置文件，非常重要！我们需要在这里告诉 Alembic 去哪里找我们的 ORM 模型。

alembic/versions/: 这个文件夹将存放我们所有的“迁移脚本”。

打开alembic.ini文件，找到 sqlalchemy.url 这一行，修改它便可以使其指向我们的postgres数据库。但是针对多环境部署的话就不需要这一行，注释掉它。之后在alembic/env.py中去配置数据库地址。进行如下修改：

```python
from app.model.base import Base

load_dotenv()

database_url = os.getenv("ALEMBIC_DATABASE_URI")
if database_url:
    config.set_main_option("sqlalchemy.url", database_url)

```

下一步也是最关键的一步，我们需要让 Alembic “看到”我们定义的 ORM 模型，打开alembic/env.py，进行以下修改：

```python
# alembic/env.py
# ... (前面的import) ...
# --- 关键修改：让Alembic知道我们的模型 ---
# 1. 导入我们定义的Base
from app.model.base import Base
# 2. 找到 target_metadata = None 这一行，修改为：
target_metadata = Base.metadata
# ... (后面的代码) ...
```

完成这个步骤之后，现在 Alembic 已经和我们的项目关联起来了，接下来可以利用 Alembic 生成迁移文件，并且同步迁移到数据库了。

## 4. Alembic 三板斧：生成、升级、降级

Alembic 的核心工作流，就是这三个命令的循环。假设我们已经在 models/demo.py 中定义了第一个 users 模型。现在，我们想让 Alembic 为我们创建对应的数据库表，只需要执行以下命令：

```python
alembic revision --autogenerate -m "create users table"
```

revision: 创建一个新的迁移版本。

--autogenerate: Alembic 最神奇的地方！ 它会自动比对你当前的模型（由 target_metadata 指

定）和数据库中当前的表结构，然后自动生成差异部分的迁移代码！

-m "...": 为这次迁移写一个清晰的注释，就像 git commit -m 一样，在这里注释可以不填。

执行成功后，打开 alembic/versions/文件夹，你会看到一个新生成的Python文件，文件名类似

xxxx_create_users_table.py。打开它看到Alembic 为我们自动生成了 upgrade（升级）和 downgrade（降级）两个函数！

上面的命令只是生成了“设计图”（迁移脚本），数据库里现在还是空的。要真正执行它，我们使用

upgrade 命令，如下：

```python
# 将数据库升级到最新的版本
alembic upgrade head
```

head 代表最新的一个版本。

执行后，用你的数据库客户端（如 Navicat）连接数据库，你会惊喜地发现，users 表已经带着所有正确的列和约束，被完美地创建出来了！如果我们发现这次上线有问题，想回滚怎么办？downgrade 命令就是我们的“时光机”：

```python
# 回滚一个版本
alembic downgrade -1
```

执行后， downgrade()** 函数里的 **op.drop_table('users')** 就会被执行， **users** 表就会被安全地删除，并且每次我们修改的 ORM，都会被 Alembic 记录，这样就形成了一个增量的 **迁移文件** 列表，可以记录每一次版本变动的表结构信息。

## 5. 迭代开发的工作流

现在，你的日常开发流程将变得非常清晰和安全：

1. 在你的 Python 代码中，修改你的ORM模型（比如给 **User** 模型增加一个 **email** 字段）。
2. **执行 **alembic revision --autogenerate -m "Add email to user"**，自动生成新的迁移脚**本。
3. 检查一下新生成的脚本，确认 **op.add_column(...)** 等操作符合你的预期。
4. 执行 **alembic upgrade head**，将新的列安全地添加到数据库表中，原有数据不会丢失！
5. 提交你的代码和新的迁移脚本到 Git。
6. 你的同事拉取代码后，只需要执行 **alembic upgrade head**，他们的本地数据库就和你完全同步了！
