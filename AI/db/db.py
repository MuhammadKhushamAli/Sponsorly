from pymongo import AsyncMongoClient, database
import pymongo
import re
from typing import List, Dict, Optional

class MongoDBManager:

    GENERIC_STOPWORDS = {
        "all",
        "any",
        "none",
        "sponsor",
        "sponsors",
        "creator",
        "creators",
        "campaign",
        "campaigns",
        "db",
        "database",
        "list",
        "show",
        "available",
        "sponsorly",
    }

    def __init__(self):
        self.__client: AsyncMongoClient = None
        self.db: database = None

    async def connect_db(self, mongo_db_uri: str, db_name: str) -> None:
        """Connects to the MongoDB database asyncrounously and return the client"""
        try:
            self.__client = AsyncMongoClient(
                mongo_db_uri,
                server_api=pymongo.server_api.ServerApi(
                    version="1",
                    strict=False,
                    deprecation_errors=True
                )
            )
            self.db = self.__client[db_name]
            print("Connected to MongoDB")
        except Exception as e:
            raise Exception(f"Unable to Connect to Mongo DB: {e}")
    
    async def close_connection(self) -> None:
        """Closes the connection to the MongoDB database"""
        try:
            if self.__client is not None:
                await self.__client.close()
        except Exception as e:
            raise Exception(f"Error in cLossing DB connection {e}")

    @classmethod
    def _clean_tags(cls, tags: Optional[List[str]]) -> List[str]:
        cleaned: List[str] = []
        for t in (tags or []):
            if not isinstance(t, str):
                continue
            token = t.strip()
            if not token or token.lower() in cls.GENERIC_STOPWORDS:
                continue
            cleaned.append(token)
        return cleaned

    @staticmethod
    def _format_rating(value) -> str:
        """Safely formats Decimal128, int, float, or None ratings into a clean string."""
        if value is None:
            return "0"
        if hasattr(value, "to_decimal"):
            try:
                value = value.to_decimal()
            except Exception:
                return str(value)
        try:
            num = float(value)
            if num.is_integer():
                return str(int(num))
            return f"{num:.2f}".rstrip("0").rstrip(".")
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _format_reviews(reviews: Optional[List[Dict]]) -> str:
        if not reviews:
            return "None"
        items = []
        for r in reviews:
            if not isinstance(r, dict):
                continue
            rating = r.get("rating")
            comment = (r.get("comment") or "").strip()
            rating_str = f"{rating}/5" if rating is not None else "N/A"
            if comment:
                items.append(f'{rating_str} - "{comment}"')
            else:
                items.append(rating_str)
        return "; ".join(items) if items else "None"

    @staticmethod
    def _format_links(links: Optional[List[Dict]]) -> str:
        if not links:
            return "None"
        items = []
        for link in links:
            if not isinstance(link, dict):
                continue
            platform = (link.get("platform") or "").strip()
            url = (link.get("url") or "").strip()
            if platform and url:
                items.append(f"{platform}: {url}")
            elif url:
                items.append(url)
            elif platform:
                items.append(platform)
        return "; ".join(items) if items else "None"

    @staticmethod
    def _format_list(values: Optional[List[str]]) -> str:
        if not values:
            return "None"
        cleaned = [str(v).strip() for v in values if isinstance(v, str) and v.strip()]
        return ", ".join(cleaned) if cleaned else "None"

    def _build_match_stage(self, tags: List[str], fields: List[str]) -> Optional[Dict]:
        """Builds a case-insensitive regex $match stage across the given fields."""
        cleaned = self._clean_tags(tags)
        if not cleaned or not fields:
            return None
        patterns = [re.compile(re.escape(tag), re.IGNORECASE) for tag in cleaned]
        return {
            "$match": {
                "$or": [{field: {"$in": patterns}} for field in fields]
            }
        }

    def _build_tag_match_stage(self, tags: List[str]) -> Optional[Dict]:
        """Builds a case-insensitive regex match stage, or None when no tags are given."""
        return self._build_match_stage(tags, ["tags", "title", "description"])

    async def sponsors_finder(self, tags: List[str]) -> str:
        """Finds registered sponsor profiles (with linked user info, reviews, and campaigns)."""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        cleaned_tags = self._clean_tags(tags)
        collection = self.db["sponsors"]

        base_pipeline: List[Dict] = [
            {
                "$lookup": {
                    "from": "users",
                    "localField": "user",
                    "foreignField": "_id",
                    "as": "user_detail",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "name": 1,
                                "email": 1,
                                "location": 1,
                                "bio": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$addFields": {
                    "user_detail": {"$arrayElemAt": ["$user_detail", 0]}
                }
            },
            {
                "$lookup": {
                    "from": "reviews",
                    "localField": "ratings",
                    "foreignField": "_id",
                    "as": "review_details",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "rating": 1,
                                "comment": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$lookup": {
                    "from": "sponsorcampaigns",
                    "localField": "_id",
                    "foreignField": "sponsorId",
                    "as": "campaigns",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "title": 1,
                                "budget": 1,
                                "tags": 1,
                                "description": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "user_detail": 1,
                    "industries": 1,
                    "rating": 1,
                    "review_details": 1,
                    "campaigns": 1,
                }
            },
        ]

        match_fields = [
            "industries",
            "user_detail.name",
            "user_detail.bio",
            "user_detail.location",
            "campaigns.title",
            "campaigns.tags",
            "campaigns.description",
        ]
        match_stage = self._build_match_stage(cleaned_tags, match_fields)

        fallback = False
        pipeline = list(base_pipeline)
        if match_stage is not None:
            pipeline.append(match_stage)
        pipeline.append({"$limit": 20})

        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]

        if not docs and match_stage is not None:
            fallback = True
            fallback_cursor = await collection.aggregate([*base_pipeline, {"$limit": 20}])
            docs = [doc async for doc in fallback_cursor]

        if not docs:
            users_cursor = self.db["users"].find(
                {"role": "sponsor"},
                {"_id": 0, "name": 1, "email": 1, "location": 1, "bio": 1},
            ).limit(20)
            user_docs = [doc async for doc in users_cursor]
            if not user_docs:
                return "No sponsors found in Sponsorly."

            blocks = []
            for user in user_docs:
                blocks.append(
                    "\n".join([
                        f"Sponsor: {user.get('name') or 'N/A'}",
                        f"Email: {user.get('email') or 'N/A'}",
                        f"Location: {user.get('location') or 'N/A'}",
                        f"Bio: {user.get('bio') or 'N/A'}",
                    ])
                )
            header = "Registered sponsors in Sponsorly:\n"
            if cleaned_tags:
                header = (
                    f"No sponsors matched exact filters ({', '.join(cleaned_tags)}). "
                    "Here are the registered sponsors in Sponsorly:\n"
                )
            return header + "\n\n".join(blocks)

        blocks = []
        for doc in docs:
            user = doc.get("user_detail") or {}
            campaigns = doc.get("campaigns") or []
            if campaigns:
                campaign_lines = []
                for c in campaigns:
                    campaign_lines.append(
                        f"  - {c.get('title') or 'Untitled'} | "
                        f"Budget: {c.get('budget', 'N/A')} | "
                        f"Tags: {self._format_list(c.get('tags'))} | "
                        f"Description: {c.get('description') or 'N/A'}"
                    )
                campaigns_str = "\n" + "\n".join(campaign_lines)
            else:
                campaigns_str = " None"

            blocks.append(
                "\n".join([
                    f"Sponsor: {user.get('name') or 'N/A'}",
                    f"Email: {user.get('email') or 'N/A'}",
                    f"Location: {user.get('location') or 'N/A'}",
                    f"Bio: {user.get('bio') or 'N/A'}",
                    f"Industries: {self._format_list(doc.get('industries'))}",
                    f"Rating: {self._format_rating(doc.get('rating'))}/5",
                    f"Reviews: {self._format_reviews(doc.get('review_details'))}",
                    f"Campaigns:{campaigns_str}",
                ])
            )

        if fallback:
            header = (
                f"No sponsors matched exact filters ({', '.join(cleaned_tags)}). "
                "Here are the available sponsors in Sponsorly:\n"
            )
        elif cleaned_tags:
            header = f"Sponsors matching ({', '.join(cleaned_tags)}):\n"
        else:
            header = "Registered sponsors in Sponsorly:\n"

        return header + "\n\n".join(blocks)

    async def creators_finder(self, tags: List[str]) -> str:
        """Finds registered creator profiles (with linked user info, reviews, and campaigns)."""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        cleaned_tags = self._clean_tags(tags)
        collection = self.db["creators"]

        base_pipeline: List[Dict] = [
            {
                "$lookup": {
                    "from": "users",
                    "localField": "user",
                    "foreignField": "_id",
                    "as": "user_detail",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "name": 1,
                                "email": 1,
                                "location": 1,
                                "bio": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$addFields": {
                    "user_detail": {"$arrayElemAt": ["$user_detail", 0]}
                }
            },
            {
                "$lookup": {
                    "from": "reviews",
                    "localField": "reviews",
                    "foreignField": "_id",
                    "as": "review_details",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "rating": 1,
                                "comment": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$lookup": {
                    "from": "creatorcampaigns",
                    "localField": "_id",
                    "foreignField": "creatorId",
                    "as": "campaigns",
                    "pipeline": [
                        {
                            "$project": {
                                "_id": 0,
                                "title": 1,
                                "ratePerHour": 1,
                                "tags": 1,
                                "description": 1,
                            }
                        }
                    ],
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "user_detail": 1,
                    "niche": 1,
                    "followersCount": 1,
                    "links": 1,
                    "rating": 1,
                    "review_details": 1,
                    "campaigns": 1,
                }
            },
        ]

        match_fields = [
            "niche",
            "user_detail.name",
            "user_detail.bio",
            "user_detail.location",
            "campaigns.title",
            "campaigns.tags",
            "campaigns.description",
        ]
        match_stage = self._build_match_stage(cleaned_tags, match_fields)

        fallback = False
        pipeline = list(base_pipeline)
        if match_stage is not None:
            pipeline.append(match_stage)
        pipeline.append({"$limit": 20})

        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]

        if not docs and match_stage is not None:
            fallback = True
            fallback_cursor = await collection.aggregate([*base_pipeline, {"$limit": 20}])
            docs = [doc async for doc in fallback_cursor]

        if not docs:
            users_cursor = self.db["users"].find(
                {"role": "creator"},
                {"_id": 0, "name": 1, "email": 1, "location": 1, "bio": 1},
            ).limit(20)
            user_docs = [doc async for doc in users_cursor]
            if not user_docs:
                return "No creators found in Sponsorly."

            blocks = []
            for user in user_docs:
                blocks.append(
                    "\n".join([
                        f"Creator: {user.get('name') or 'N/A'}",
                        f"Email: {user.get('email') or 'N/A'}",
                        f"Location: {user.get('location') or 'N/A'}",
                        f"Bio: {user.get('bio') or 'N/A'}",
                    ])
                )
            header = "Registered creators in Sponsorly:\n"
            if cleaned_tags:
                header = (
                    f"No creators matched exact filters ({', '.join(cleaned_tags)}). "
                    "Here are the registered creators in Sponsorly:\n"
                )
            return header + "\n\n".join(blocks)

        blocks = []
        for doc in docs:
            user = doc.get("user_detail") or {}
            campaigns = doc.get("campaigns") or []
            if campaigns:
                campaign_lines = []
                for c in campaigns:
                    campaign_lines.append(
                        f"  - {c.get('title') or 'Untitled'} | "
                        f"Rate Per Hour: {c.get('ratePerHour', 'N/A')} | "
                        f"Tags: {self._format_list(c.get('tags'))} | "
                        f"Description: {c.get('description') or 'N/A'}"
                    )
                campaigns_str = "\n" + "\n".join(campaign_lines)
            else:
                campaigns_str = " None"

            blocks.append(
                "\n".join([
                    f"Creator: {user.get('name') or 'N/A'}",
                    f"Email: {user.get('email') or 'N/A'}",
                    f"Location: {user.get('location') or 'N/A'}",
                    f"Bio: {user.get('bio') or 'N/A'}",
                    f"Niche: {self._format_list(doc.get('niche'))}",
                    f"Followers: {doc.get('followersCount', 0)}",
                    f"Rating: {self._format_rating(doc.get('rating'))}/5",
                    f"Links: {self._format_links(doc.get('links'))}",
                    f"Reviews: {self._format_reviews(doc.get('review_details'))}",
                    f"Campaigns:{campaigns_str}",
                ])
            )

        if fallback:
            header = (
                f"No creators matched exact filters ({', '.join(cleaned_tags)}). "
                "Here are the available creators in Sponsorly:\n"
            )
        elif cleaned_tags:
            header = f"Creators matching ({', '.join(cleaned_tags)}):\n"
        else:
            header = "Registered creators in Sponsorly:\n"

        return header + "\n\n".join(blocks)
        
    async def creator_compaign_finder(self, tags: List[str]) -> str:
        """It Find the creator's compaigns by matching the tags with sponsor's desired tags"""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        collection = self.db["creatorcampaigns"]
        cleaned_tags = self._clean_tags(tags)

        base_pipeline: List[Dict] = [
            {
                "$lookup": {
                    "from": "creators",
                    "localField": "creatorId",
                    "foreignField": "_id",
                    "as": "creator_detail",
                    "pipeline": [
                        {
                            "$lookup": {
                                "from": "users",
                                "localField": "user",
                                "foreignField": "_id",
                                "as": "user_detail",
                                "pipeline": [
                                    {
                                        "$project": {
                                            "_id": 0,
                                            "name": 1,
                                            "email": 1,
                                            "location": 1,
                                            "bio": 1,
                                        }
                                    }
                                ]
                            }
                        },
                        {
                            "$lookup": {
                                "from": "reviews",
                                "localField": "reviews",
                                "foreignField": "_id",
                                "as": "reviews",
                                "pipeline": [
                                    {
                                        "$project": {
                                            "_id": 0,
                                            "rating": 1,
                                            "comment": 1
                                        }
                                    }
                                ]
                            }
                        },
                        {
                            "$addFields": {
                                "user_detail": {
                                    "$arrayElemAt": ["$user_detail", 0]
                                },
                            }
                        },
                        {
                            "$project": {
                                "_id": 0,
                                "user_detail": 1,
                                "niche": 1,
                                "links": 1,
                                "rating": 1,
                                "reviews": 1,
                                "followersCount": 1
                            }
                        }
                    ]
                }
            },
            {
                "$addFields": {
                    "creator_detail": {
                        "$arrayElemAt": ["$creator_detail", 0]
                    }
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "title": 1,
                    "ratePerHour": 1,
                    "tags": 1,
                    "description": 1,
                    "creator_detail": 1
                }
            },
        ]

        match_fields = [
            "tags",
            "title",
            "description",
            "creator_detail.niche",
            "creator_detail.user_detail.name",
            "creator_detail.user_detail.bio",
            "creator_detail.user_detail.location",
        ]
        match_stage = self._build_match_stage(cleaned_tags, match_fields)

        fallback = False
        pipeline = list(base_pipeline)
        if match_stage is not None:
            pipeline.append(match_stage)
        pipeline.append({"$limit": 20})

        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]

        if not docs and match_stage is not None:
            fallback = True
            fallback_cursor = await collection.aggregate([*base_pipeline, {"$limit": 20}])
            docs = [doc async for doc in fallback_cursor]

        if not docs:
            return "No creator campaigns found."

        blocks = []
        for doc in docs:
            creator = doc.get("creator_detail") or {}
            user = creator.get("user_detail") or {}
            blocks.append(
                "\n".join([
                    f"Campaign Title: {doc.get('title') or 'N/A'}",
                    f"Rate Per Hour: {doc.get('ratePerHour', 'N/A')}",
                    f"Tags: {self._format_list(doc.get('tags'))}",
                    f"Description: {doc.get('description') or 'N/A'}",
                    f"Creator Name: {user.get('name') or 'N/A'}",
                    f"Creator Email: {user.get('email') or 'N/A'}",
                    f"Creator Location: {user.get('location') or 'N/A'}",
                    f"Creator Bio: {user.get('bio') or 'N/A'}",
                    f"Creator Niche: {self._format_list(creator.get('niche'))}",
                    f"Followers: {creator.get('followersCount', 0)}",
                    f"Rating: {self._format_rating(creator.get('rating'))}/5",
                    f"Links: {self._format_links(creator.get('links'))}",
                    f"Reviews: {self._format_reviews(creator.get('reviews'))}",
                ])
            )

        if fallback:
            header = (
                f"No creator campaigns matched exact filters ({', '.join(cleaned_tags)}). "
                "Here are the available creator campaigns:\n"
            )
        elif cleaned_tags:
            header = f"Creator campaigns matching ({', '.join(cleaned_tags)}):\n"
        else:
            header = "Available creator campaigns:\n"

        return header + "\n\n".join(blocks)
    
    async def sponsors_compaigns_finder(self, tags: List[str]) -> str:
        """It Find the sponsors's compaigns by matching the tags with creator's desired tags"""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        collection = self.db["sponsorcampaigns"]
        cleaned_tags = self._clean_tags(tags)
        
        base_pipeline: List[Dict] = [
            {
                "$lookup": {
                    "from": "sponsors",
                    "localField": "sponsorId",
                    "foreignField": "_id",
                    "as": "sponsor_detail",
                    "pipeline": [
                        {
                            "$lookup": {
                                "from": "users",
                                "localField": "user",
                                "foreignField": "_id",
                                "as": "user_detail",
                                "pipeline": [
                                    {
                                        "$project": {
                                            "_id": 0,
                                            "name": 1,
                                            "email": 1,
                                            "location": 1,
                                            "bio": 1,
                                        }
                                    }
                                ]
                            }
                        },
                        {
                            "$lookup": {
                                "from": "reviews",
                                "localField": "ratings",
                                "foreignField": "_id",
                                "as": "ratings",
                                "pipeline": [
                                    {
                                        "$project": {
                                            "_id": 0,
                                            "rating": 1,
                                            "comment": 1
                                        }
                                    }
                                ]
                            }
                        },
                        {
                            "$addFields": {
                                "user_detail": {
                                    "$arrayElemAt": ["$user_detail", 0]
                                },
                            }
                        },
                        {
                            "$project": {
                                "_id": 0,
                                "user_detail": 1,
                                "industries": 1,
                                "rating": 1,
                                "ratings": 1
                            }
                        }
                    ]
                }
            },
            {
                "$addFields": {
                    "sponsor_detail": {
                        "$arrayElemAt": ["$sponsor_detail", 0]
                    }
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "title": 1,
                    "budget": 1,
                    "tags": 1,
                    "description": 1,
                    "sponsor_detail": 1
                }
            },
        ]

        match_fields = [
            "tags",
            "title",
            "description",
            "sponsor_detail.industries",
            "sponsor_detail.user_detail.name",
            "sponsor_detail.user_detail.bio",
            "sponsor_detail.user_detail.location",
        ]
        match_stage = self._build_match_stage(cleaned_tags, match_fields)

        fallback = False
        pipeline = list(base_pipeline)
        if match_stage is not None:
            pipeline.append(match_stage)
        pipeline.append({"$limit": 20})

        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]

        if not docs and match_stage is not None:
            fallback = True
            fallback_cursor = await collection.aggregate([*base_pipeline, {"$limit": 20}])
            docs = [doc async for doc in fallback_cursor]

        if not docs:
            return "No sponsor campaigns found."

        blocks = []
        for doc in docs:
            sponsor = doc.get("sponsor_detail") or {}
            user = sponsor.get("user_detail") or {}
            blocks.append(
                "\n".join([
                    f"Campaign Title: {doc.get('title') or 'N/A'}",
                    f"Budget: {doc.get('budget', 'N/A')}",
                    f"Tags: {self._format_list(doc.get('tags'))}",
                    f"Description: {doc.get('description') or 'N/A'}",
                    f"Sponsor Name: {user.get('name') or 'N/A'}",
                    f"Sponsor Email: {user.get('email') or 'N/A'}",
                    f"Sponsor Location: {user.get('location') or 'N/A'}",
                    f"Sponsor Bio: {user.get('bio') or 'N/A'}",
                    f"Sponsor Industries: {self._format_list(sponsor.get('industries'))}",
                    f"Rating: {self._format_rating(sponsor.get('rating'))}/5",
                    f"Reviews: {self._format_reviews(sponsor.get('ratings'))}",
                ])
            )

        if fallback:
            header = (
                f"No sponsor campaigns matched exact filters ({', '.join(cleaned_tags)}). "
                "Here are the available sponsor campaigns:\n"
            )
        elif cleaned_tags:
            header = f"Sponsor campaigns matching ({', '.join(cleaned_tags)}):\n"
        else:
            header = "Available sponsor campaigns:\n"

        return header + "\n\n".join(blocks)


mongo_db_manager: MongoDBManager = MongoDBManager()