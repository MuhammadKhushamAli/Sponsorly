from pymongo import AsyncMongoClient, database
import pymongo
import re
from typing import List, Dict, Optional

class MongoDBManager:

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

    @staticmethod
    def _clean_tags(tags: Optional[List[str]]) -> List[str]:
        return [t.strip() for t in (tags or []) if isinstance(t, str) and t.strip()]

    def _build_tag_match_stage(self, tags: List[str]) -> Optional[Dict]:
        """Builds a case-insensitive regex match stage, or None when no tags are given."""
        cleaned = self._clean_tags(tags)
        if not cleaned:
            return None
        patterns = [re.compile(re.escape(tag), re.IGNORECASE) for tag in cleaned]
        return {
            "$match": {
                "$or": [
                    {"tags": {"$in": patterns}},
                    {"title": {"$in": patterns}},
                    {"description": {"$in": patterns}},
                ]
            }
        }
        
    async def creator_compaign_finder(self, tags: List[str]) -> str:
        """It Find the creator's compaigns by matching the tags with sponsor's desired tags"""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        collection = self.db["creatorcampaigns"]
        cleaned_tags = self._clean_tags(tags)

        pipeline: List[Dict] = []
        match_stage = self._build_tag_match_stage(cleaned_tags)
        if match_stage is not None:
            pipeline.append(match_stage)

        pipeline.extend([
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
                                            "location": 1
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
                                "previousProjects": 1,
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
            {
                "$limit": 20
            }
        ])
        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]
        if not docs:
            if cleaned_tags:
                return f"No creator campaigns matched tags: {', '.join(cleaned_tags)}."
            return "No creator campaigns found."

        returned_str: str = "The creators compaigns matched to your desired tags are:\n" + "\n\n".join(
            [
                f"Compaign has:\nTitle: {doc.get('title', 'N/A')}\nRate Per Hour: {doc.get('ratePerHour', 'N/A')}\nTags: {doc.get('tags', [])}\nDescription: {doc.get('description', 'N/A')}\nCreator Details: {doc.get('creator_detail') or {}}"
                for doc in docs
            ]
        )

        return returned_str
    
    async def sponsors_compaigns_finder(self, tags: List[str]) -> str:
        """It Find the sponsors's compaigns by matching the tags with creator's desired tags"""
        if self.db is None:
            raise RuntimeError("MongoDB is not connected")

        collection = self.db["sponsorcampaigns"]
        cleaned_tags = self._clean_tags(tags)
        
        pipeline: List[Dict] = []
        match_stage = self._build_tag_match_stage(cleaned_tags)
        if match_stage is not None:
            pipeline.append(match_stage)

        pipeline.extend([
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
                                            "location": 1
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
                                "previousProjects": 1,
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
            {
                "$limit": 20
            }
        ])
 
        result_cursor = await collection.aggregate(pipeline)
        docs = [doc async for doc in result_cursor]
        if not docs:
            if cleaned_tags:
                return f"No sponsor campaigns matched tags: {', '.join(cleaned_tags)}."
            return "No sponsor campaigns found."

        returned_str: str = "The sponsors compaigns matched to your desired tags are:\n" + "\n\n".join(
            [
                f"Compaign has:\nTitle: {doc.get('title', 'N/A')}\nBudget: {doc.get('budget', 'N/A')}\nTags: {doc.get('tags', [])}\nDescription: {doc.get('description', 'N/A')}\nSponsor Details: {doc.get('sponsor_detail') or {}}"
                for doc in docs
            ]
        )

        return returned_str


mongo_db_manager: MongoDBManager = MongoDBManager()