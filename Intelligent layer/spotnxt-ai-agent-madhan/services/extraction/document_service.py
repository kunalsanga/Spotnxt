import logging
import asyncio
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.extraction.document_parser import parse_document
from services.extraction.document_intelligence import analyze_document, analyze_image
from services.external_storage import s3_client, S3_BUCKET_NAME, AWS_REGION
from models.meta.document_upload import DocumentUpload, DocumentStatus

logger = logging.getLogger(__name__)

class DocumentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def process_document(
        self, 
        user_id: int, 
        file_bytes: bytes, 
        filename: str, 
        content_type: Optional[str] = None
    ) -> DocumentUpload:
        """
        Production-grade document processing:
        1. Save initial record in DB.
        2. Upload raw bytes to S3.
        3. Parse text content.
        4. (Optional) Run AI analysis if auto_analyze=True.
        """
        # 1. Create DB entry
        doc_entry = DocumentUpload(
            user_id=user_id,
            filename=filename,
            file_type=filename.rsplit(".", 1)[-1].lower() if "." in filename else "unknown",
            status=DocumentStatus.PENDING
        )
        self.db.add(doc_entry)
        await self.db.flush()  # Get the ID
        
        doc_id = doc_entry.id
        logger.info(f"[DocumentService] Starting processing for doc_id={doc_id} ({filename})")

        try:
            # 2. Upload to S3 (Background or Serial)
            s3_key = f"documents/user_{user_id}/{doc_id}_{filename}"
            await asyncio.to_thread(
                self._upload_bytes_to_s3,
                file_bytes,
                s3_key,
                content_type or "application/octet-stream"
            )
            doc_entry.s3_url = f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{s3_key}"
            logger.info(f"[DocumentService] Uploaded to S3: {doc_entry.s3_url}")

            # 3. Parse Content
            parsed = parse_document(file_bytes, filename, content_type)
            if parsed.parse_error:
                doc_entry.status = DocumentStatus.FAILED
                doc_entry.error_message = parsed.parse_error
                await self.db.commit()
                return doc_entry

            doc_entry.raw_text = parsed.raw_text
            doc_entry.status = DocumentStatus.PARSED
            await self.db.flush()

            # 4. Analyze Intelligence
            # We do it immediately for the current agent flow
            try:
                if parsed.file_type == "image":
                    # For images, we use base64 in metadata for the analysis tool
                    intelligence = await analyze_image(
                        image_b64=parsed.metadata.get("image_b64", ""),
                        filename=filename,
                        metadata=parsed.metadata
                    )
                else:
                    intelligence = await analyze_document(
                        raw_text=parsed.raw_text,
                        filename=filename,
                        file_type=parsed.file_type,
                        metadata=parsed.metadata
                    )
                
                doc_entry.intelligence_json = intelligence.model_dump()
                doc_entry.status = DocumentStatus.ANALYZED
                logger.info(f"[DocumentService] Intelligence complete for doc_id={doc_id}")
            except Exception as e:
                logger.error(f"[DocumentService] Intelligence failed for doc_id={doc_id}: {e}")
                doc_entry.error_message = f"Intelligence analysis failed: {str(e)}"
                # We don't mark as FAILED because parsing succeeded; it's a soft failure

            await self.db.commit()
            return doc_entry

        except Exception as e:
            logger.error(f"[DocumentService] Critical failure processing doc_id={doc_id}: {e}")
            doc_entry.status = DocumentStatus.FAILED
            doc_entry.error_message = str(e)
            await self.db.commit()
            raise e

    def _upload_bytes_to_s3(self, content: bytes, key: str, content_type: str):
        """Sync wrapper for S3 upload."""
        s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=key,
            Body=content,
            ContentType=content_type
        )

    async def get_document(self, doc_id: int) -> Optional[DocumentUpload]:
        result = await self.db.execute(select(DocumentUpload).where(DocumentUpload.id == doc_id))
        return result.scalar_one_or_none()
