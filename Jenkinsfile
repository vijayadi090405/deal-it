pipeline {
  agent any
  options {
    timestamps()
    disableConcurrentBuilds()
    buildDiscarder(logRotator(numToKeepStr: '10'))
    timeout(time: 20, unit: 'MINUTES')
  }
  environment {
    PYTHONUNBUFFERED = '1'
    PIP_DISABLE_PIP_VERSION_CHECK = '1'
    BUILD_TAG_NAME = "dealit-${BUILD_NUMBER}"
  }
  stages {
    stage('Checkout & inspect') {
      steps {
        checkout scm
        sh 'python3 --version'
        sh 'git status --short'
      }
    }
    stage('Python tests') {
      steps {
        sh 'python3 -m venv .ci-venv'
        sh '.ci-venv/bin/python -m pip install -r requirements.txt pytest'
        sh '.ci-venv/bin/python -m compileall -q app.py tests'
        sh 'mkdir -p test-results'
        sh '.ci-venv/bin/python -m pytest -q --junitxml=test-results/python-junit.xml tests/test_app.py'
      }
      post { always { junit allowEmptyResults: true, testResults: 'test-results/*.xml' } }
    }
    stage('Java ranker · Maven + JUnit 5') {
      steps {
        dir('ranking-service') {
          sh 'mvn -B -ntp clean test package'
        }
      }
    }
    stage('Selenium browser smoke (opt-in)') {
      when { expression { return env.SELENIUM_ENABLED == 'true' } }
      steps {
        sh '.ci-venv/bin/python -m pip install selenium'
        sh 'DEALIT_HOST=127.0.0.1 DEALIT_PORT=8787 .ci-venv/bin/python app.py > /tmp/dealit-ci-server.log 2>&1 & echo $! > /tmp/dealit-ci-server.pid'
        sh 'sleep 3'
        sh 'DEALIT_RUN_SELENIUM=1 .ci-venv/bin/python -m pytest -q tests/test_ui_selenium.py'
      }
      post { always { sh 'if [ -f /tmp/dealit-ci-server.pid ]; then kill $(cat /tmp/dealit-ci-server.pid) 2>/dev/null || true; fi' } }
    }
    stage('Static analysis') {
      when { expression { return env.SONAR_HOST_URL?.trim() } }
      steps {
        withSonarQubeEnv('SonarQube') {
          sh 'sonar-scanner -Dsonar.projectVersion=1.0.${BUILD_NUMBER}'
        }
      }
    }
    stage('Build container images') {
      when { expression { return fileExists('Dockerfile') } }
      steps {
        sh 'docker build -t dealit/app:${BUILD_NUMBER} .'
        sh 'docker build -t dealit/ranking-service:${BUILD_NUMBER} ranking-service'
      }
    }
    stage('Package source') {
      steps {
        sh 'git archive --format=zip --output=dealit-${BUILD_NUMBER}.zip HEAD'
        archiveArtifacts artifacts: 'dealit-${BUILD_NUMBER}.zip', fingerprint: true
      }
    }
  }
  post {
    always { deleteDir() }
    success { echo 'Deal-It passed the configured test/build gates.' }
    failure { echo 'A pipeline stage failed. Review the stage log before releasing.' }
  }
}
