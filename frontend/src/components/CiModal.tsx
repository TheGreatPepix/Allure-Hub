import { Alert, Modal, Typography } from 'antd';
import { useTranslation } from 'react-i18next';
import type { Project } from '../types';

interface CiModalProps {
  project: Project | null;
  onClose: () => void;
}

export function CiModal({ project, onClose }: CiModalProps) {
  const { t } = useTranslation();
  if (!project) return null;
  const snippet = `allure_hub_upload:
  stage: deploy
  image: alpine:3.21
  needs: [allure_report] # ${t('ci.needsComment')}
  variables:
    ALLURE_HUB_URL: "${window.location.origin}"
    ALLURE_HUB_PROJECT: "${project.slug}"
  script:
    - apk add --no-cache curl zip
    - zip -qr allure-report.zip allure-report # ${t('ci.zipComment')}
    - |
      curl --fail --show-error --retry 3 --retry-all-errors \\
        -H "Authorization: Bearer $ALLURE_HUB_TOKEN" \\
        -F "file=@allure-report.zip" \\
        -F "branch=$CI_COMMIT_REF_NAME" \\
        -F "commit_sha=$CI_COMMIT_SHA" \\
        -F "pipeline_id=$CI_PIPELINE_ID" \\
        -F "pipeline_url=$CI_PIPELINE_URL" \\
        "$ALLURE_HUB_URL/api/v1/projects/$ALLURE_HUB_PROJECT/reports"`;

  return (
    <Modal open title={`GitLab CI · ${project.name}`} onCancel={onClose} footer={null} width={820}>
      <Alert
        type="warning"
        showIcon
        message={t('ci.tokenWarning')}
      />
      <Typography.Paragraph type="secondary" className="ci-description">
        {t('ci.description')}
      </Typography.Paragraph>
      <Typography.Paragraph copyable={{ text: snippet }} className="copy-snippet">
        {t('ci.copy')}
      </Typography.Paragraph>
      <pre className="code-block">{snippet}</pre>
    </Modal>
  );
}
